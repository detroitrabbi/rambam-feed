#!/usr/bin/env python3
"""Daily Rambam podcast feed builder — private feed for Yisrael Pinson.

Reads the day's 3 chapters of Mishneh Torah (3-chapters-a-day cycle) as read
aloud in Hebrew by Rabbi Chaim Baruch Alevsky (TAG613 / Tools for Torah),
stitches the 3 chapter MP3s into one episode per day, and (re)generates a
private RSS feed for Pocket Casts on Android Auto.

Audio source (verified 2026-12-20):
  https://tag613.org/rambam — "Daily Rambam Audio ... Simple, 'quick' reading
  by Chayim B. Alevsky." Files are hosted on img1.wsimg.com (GoDaddy) at
  https://img1.wsimg.com/blobby/go/e73533cb-f091-4da3-9076-232cdfc81e70/downloads/
  Rambam-{book:02d}-{set:02d}-{chapter:02d}-{Sefer}-{Set}-{chapter:02d}.mp3
  The ?ver= query param on the site's links is a cache-buster; the files serve
  fine without it (verified: identical bytes, HTTP 200).

Calendar (verified 2026-12-20 against Chabad.org's daily Rambam pages,
  tag613.org/rambam, and derekhlearning.com's monthly calendars for 2027):
  One cycle = 339 days: 335 chapter days of 3 chapters each (1,005
  chapters) + 4 intro days at the end, in order: Hakdamah (Transmission
  of the Oral Law), Positive Mitzvot list, Negative Mitzvot list,
  Overview of Mishneh Torah. The 1,005 chapters include Hilchot Seder
  Tefilos (5 chapters, Sefer Ahavah) — the often-quoted "1,000 chapters"
  omits it, and the daily cycle does not. Verified: the cycle ending
  Jan 7, 2027 (last chapter day = Melachim 10-12); intro Jan 8-11, 2027;
  new cycle starts Jan 12, 2027 = Yesodei 1-3; next cycle ends
  Dec 12, 2027 (Melachim 10-12), intro Dec 13-16, 2027, new cycle
  Dec 17, 2027 = Yesodei 1-3. Every cycle has the same shape — no
  single-chapter day, no alternation. Anchor (cross-check): 2026-12-20 =
  Hilchot Sanhedrin 25, 26 + Hilchot Eidus 1 (global chapters 949-951).
  The daily page on tag613.org is the ground truth for "today" and is
  consulted first when reachable.

Usage:
  python3 build_feed.py episode --date 2026-12-20 [--mode stitched|chapters]
  python3 build_feed.py feed --base-url https://HOST/rambam/ [--keep-days 60]
  python3 build_feed.py check --date 2026-12-20   # print chapters + URLs only

The feed XML references {base_url}episodes/YYYY-MM-DD.mp3. That base URL must
be replaced with the real host once hosting is chosen (see README.md).
Nothing in this script publishes, submits, or uploads anything.
"""

import argparse
import datetime as dt
import html
import json
import os
import re
import subprocess
import sys
import urllib.request
import xml.etree.ElementTree as ET

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
AUDIO_DIR = os.path.join(BASE_DIR, "audio")
EPISODES_DIR = os.path.join(BASE_DIR, "episodes")
MANIFEST = os.path.join(EPISODES_DIR, "manifest.json")

TAG613_DAILY = "https://tag613.org/rambam"
WSIMG = "https://img1.wsimg.com/blobby/go/e73533cb-f091-4da3-9076-232cdfc81e70/downloads/"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}

# ---------------------------------------------------------------------------
# The 1,005-chapter table, verified 2026-12-20 from tag613.org's 14 sefer
# pages and derekhlearning.com's daily calendars for Jan-Dec 2027.
# Each entry: (book_no, book_en, book_he, set_no, set_en, set_he,
#                     n_chapters, file_token, sefer_page_url)
# file_token is the slug used in the MP3 filename for that set; a few sets
# mix tokens mid-set (noted), so constructed URLs are always verified and
# the daily/sefer pages are the authoritative source of hrefs.
# The often-quoted "1,000 chapters" omits Hilchot Seder Tefilos (5
# chapters, Ahavah set 07) — but the daily cycle studies it (Feb 11-13,
# 2027: Milah 2-3 + Seder Tefilos 1, then 2-4, then 5 + Shabbat 1-2), so
# it is in the table. 335 chapter days x 3 = 1,005; one cycle = 339 days
# including the 4 intro days. Seder Tefilos filenames vary mid-set on the
# site and are NOT the constructed pattern — verified Dec 20, 2026 from
# the Ahava sefer page: Rambam-02--07-01-Ahavah-SederTefilosKolHaShana,
# -02-...-SederTefilos-Amida-Kad, -03-...-SederTefilos-Brachos-E,
# -04-...-SederTefilos-Viduy-04, -05-...-SederTefilos-BirkatHam
# (note the double hyphen after 02, and truncated tokens). The token here
# is only a fallback; the sefer-page scrape is what finds them.
# Extras on the site that are NOT cycle chapters (excluded here):
#   Mada set 00 Hakdama (9 files) + Listing of Mitzvot (3 files) — these
#   ARE used, as the four intro days' audio (see resolve_intro_urls);
#   Zemanim Chametz set 05 file 09 Nusach Haggadah (the Haggadah text
#   itself, not a chapter; Hilchot Chametz U'Matzah has 8 chapters).
# ---------------------------------------------------------------------------
SETS = [
    (1, "Mada", "מדע", 1, "Yesodei HaTorah", "יסודי התורה", 10, "YesodeiHaTorah", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%9E%D7%93%D7%A2"),
    (1, "Mada", "מדע", 2, "Deot", "דעות", 7, "Deyos", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%9E%D7%93%D7%A2"),
    (1, "Mada", "מדע", 3, "Talmud Torah", "תלמוד תורה", 7, "TalmudTorah", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%9E%D7%93%D7%A2"),
    (1, "Mada", "מדע", 4, "Avodat Kochavim", "עבודה זרה", 12, "Avodas-Kochavim", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%9E%D7%93%D7%A2"),
    (1, "Mada", "מדע", 5, "Teshuvah", "תשובה", 10, "Teshuvah", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%9E%D7%93%D7%A2"),
    (2, "Ahavah", "אהבה", 1, "Kriat Shema", "קריאת שמע", 4, "KeriasShema", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%90%D7%94%D7%91%D7%94"),
    (2, "Ahavah", "אהבה", 2, "Tefillah", "תפילה", 15, "Tefilah", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%90%D7%94%D7%91%D7%94"),
    (2, "Ahavah", "אהבה", 3, "Tefillin, Mezuzah and Sefer Torah", "תפילין ומזוזה וספר תורה", 10, "Tefillin", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%90%D7%94%D7%91%D7%94"),
    (2, "Ahavah", "אהבה", 4, "Tzitzit", "ציצית", 3, "Tzitzis", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%90%D7%94%D7%91%D7%94"),
    (2, "Ahavah", "אהבה", 5, "Berachot", "ברכות", 11, "Brachos", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%90%D7%94%D7%91%D7%94"),
    (2, "Ahavah", "אהבה", 6, "Milah", "מילה", 3, "Milah", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%90%D7%94%D7%91%D7%94"),
    (2, "Ahavah", "אהבה", 7, "Seder Tefilos", "סדר תפילות", 5, "SederTefilos", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%90%D7%94%D7%91%D7%94"),
    (3, "Zemanim", "זמנים", 1, "Shabbat", "שבת", 30, "Shabbos", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%96%D7%9E%D7%A0%D7%99%D7%9D"),
    (3, "Zemanim", "זמנים", 2, "Eruvin", "ערובין", 8, "Eiruvin", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%96%D7%9E%D7%A0%D7%99%D7%9D"),
    (3, "Zemanim", "זמנים", 3, "Shevitat Asor", "שביתת עשור", 3, "ShevisasAsor", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%96%D7%9E%D7%A0%D7%99%D7%9D"),
    (3, "Zemanim", "זמנים", 4, "Shevitat Yom Tov", "שביתת יום טוב", 8, "ShevisasYomTov", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%96%D7%9E%D7%A0%D7%99%D7%9D"),
    (3, "Zemanim", "זמנים", 5, "Chametz U'Matzah", "חמץ ומצה", 8, "ChometzUmatzah", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%96%D7%9E%D7%A0%D7%99%D7%9D"),
    (3, "Zemanim", "זמנים", 6, "Shofar, Sukkah and Lulav", "שופר סוכה ולולב", 8, "Shofar-Sukkah-Lulav", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%96%D7%9E%D7%A0%D7%99%D7%9D"),
    (3, "Zemanim", "זמנים", 7, "Shekalim", "שקלים", 4, "Shekalim", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%96%D7%9E%D7%A0%D7%99%D7%9D"),
    (3, "Zemanim", "זמנים", 8, "Kiddush HaChodesh", "קידוש החודש", 19, "KiddushHaChodesh", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%96%D7%9E%D7%A0%D7%99%D7%9D"),
    (3, "Zemanim", "זמנים", 9, "Taaniyot", "תעניות", 5, "Taniyos", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%96%D7%9E%D7%A0%D7%99%D7%9D"),
    (3, "Zemanim", "זמנים", 10, "Megillah and Chanukah", "מגילה וחנוכה", 4, "Megilah-Chanukah", "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%96%D7%9E%D7%A0%D7%99%D7%9D"),
    (4, "Nashim", "נשים", 1, "Ishut", "אישות", 25, "Ishus", "https://tag613.org/rambam-nashim-%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%A0%D7%A9%D7%99%D7%9D"),
    (4, "Nashim", "נשים", 2, "Geirushin", "גירושין", 13, "Geirushin", "https://tag613.org/rambam-nashim-%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%A0%D7%A9%D7%99%D7%9D"),
    (4, "Nashim", "נשים", 3, "Yibbum and Chalitzah", "יבום וחליצה", 8, "YibbumChalitzah", "https://tag613.org/rambam-nashim-%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%A0%D7%A9%D7%99%D7%9D"),
    (4, "Nashim", "נשים", 4, "Naarah Betulah", "נערה בתולה", 3, "NaarahBetulah", "https://tag613.org/rambam-nashim-%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%A0%D7%A9%D7%99%D7%9D"),
    (4, "Nashim", "נשים", 5, "Sotah", "סוטה", 4, "Sotah", "https://tag613.org/rambam-nashim-%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%A0%D7%A9%D7%99%D7%9D"),
    (5, "Kedushah", "קדושה", 1, "Issurei Biah", "איסורי ביאה", 22, "IssureiBiah", "https://tag613.org/05-kedusha-%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%A7%D7%93%D7%95%D7%A9%D7%94"),
    (5, "Kedushah", "קדושה", 2, "Maachalot Assurot", "מאכלות אסורות", 17, "MaachalosAsuros", "https://tag613.org/05-kedusha-%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%A7%D7%93%D7%95%D7%A9%D7%94"),
    (5, "Kedushah", "קדושה", 3, "Shechitah", "שחיטה", 14, "Shechita", "https://tag613.org/05-kedusha-%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%A7%D7%93%D7%95%D7%A9%D7%94"),
    (6, "Haflaah", "הפלאה", 1, "Shevuot", "שבועות", 12, "Shevuos", "https://tag613.org/rambam-sefer-haflaah"),
    (6, "Haflaah", "הפלאה", 2, "Nedarim", "נדרים", 13, "Nedarim", "https://tag613.org/rambam-sefer-haflaah"),
    (6, "Haflaah", "הפלאה", 3, "Nezirut", "נזירות", 10, "Nezirus", "https://tag613.org/rambam-sefer-haflaah"),
    (6, "Haflaah", "הפלאה", 4, "Arachin and Charamin", "ערכין וחרמין", 8, "Arachin-Charamin", "https://tag613.org/rambam-sefer-haflaah"),
    (7, "Zeraim", "זרעים", 1, "Kilayim", "כלאים", 10, "Kilayim", "https://tag613.org/ramabm-zeraim"),
    (7, "Zeraim", "זרעים", 2, "Matnot Aniyim", "מתנות עניים", 10, "MatnosAniyim", "https://tag613.org/ramabm-zeraim"),
    (7, "Zeraim", "זרעים", 3, "Terumot", "תרומות", 15, "Terumos", "https://tag613.org/ramabm-zeraim"),
    (7, "Zeraim", "זרעים", 4, "Maaserot", "מעשר", 14, "Maaser", "https://tag613.org/ramabm-zeraim"),
    (7, "Zeraim", "זרעים", 5, "Maaser Sheni", "מעשר שני", 11, "MaaserSheini", "https://tag613.org/ramabm-zeraim"),
    (7, "Zeraim", "זרעים", 6, "Bikurim", "ביכורים", 12, "Bikurim", "https://tag613.org/ramabm-zeraim"),
    (7, "Zeraim", "זרעים", 7, "Shemitah and Yovel", "שמיטה ויובל", 13, "Shmitah-Yovel", "https://tag613.org/ramabm-zeraim"),
    (8, "Avodah", "עבודה", 1, "Beit HaBechirah", "בית הבחירה", 8, "BeisHabechirah", "https://tag613.org/sefer-avoda"),
    (8, "Avodah", "עבודה", 2, "Klei HaMikdash", "כלי המקדש", 10, "KleiHamikdash", "https://tag613.org/sefer-avoda"),
    (8, "Avodah", "עבודה", 3, "Biat HaMikdash", "ביאת המקדש", 9, "BiasHamikdash", "https://tag613.org/sefer-avoda"),
    (8, "Avodah", "עבודה", 4, "Issurei Mizbeach", "איסורי מזבח", 7, "IsureiMizbeiach", "https://tag613.org/sefer-avoda"),
    (8, "Avodah", "עבודה", 5, "Maaseh HaKorbanot", "מעשה הקרבנות", 19, "MaasehHaKorbanos", "https://tag613.org/sefer-avoda"),
    (8, "Avodah", "עבודה", 6, "Temidin and Musafin", "תמידין ומוספין", 10, "TemidinUMusafin", "https://tag613.org/sefer-avoda"),
    (8, "Avodah", "עבודה", 7, "Pesulei HaMukdashin", "פסולי המוקדשין", 19, "PesuleiHamukdashin", "https://tag613.org/sefer-avoda"),
    (8, "Avodah", "עבודה", 8, "Avodat Yom HaKippurim", "יום הכיפורים", 5, "YomHakipurim", "https://tag613.org/sefer-avoda"),
    (8, "Avodah", "עבודה", 9, "Meilah", "מעילה", 8, "Meilah", "https://tag613.org/sefer-avoda"),
    (9, "Korbanot", "קרבנות", 1, "Korban Pesach", "קרבן פסח", 10, "KorbanPesach", "https://tag613.org/sefer-korbanos"),
    (9, "Korbanot", "קרבנות", 2, "Chagigah", "חגיגה", 3, "Chagigah", "https://tag613.org/sefer-korbanos"),
    (9, "Korbanot", "קרבנות", 3, "Bechorot", "בכורות", 8, "Bechoros", "https://tag613.org/sefer-korbanos"),
    (9, "Korbanot", "קרבנות", 4, "Shegagot", "שגגות", 15, "Shegagos", "https://tag613.org/sefer-korbanos"),
    (9, "Korbanot", "קרבנות", 5, "Mechusrei Kapparah", "מחוסרי כפרה", 5, "MechusreiKaparah", "https://tag613.org/sefer-korbanos"),
    (9, "Korbanot", "קרבנות", 6, "Temurah", "תמורה", 4, "Temurah", "https://tag613.org/sefer-korbanos"),
    (10, "Taharah", "טהרה", 1, "Tumot Met", "טומאת מת", 25, "Tumas-Meis", "https://tag613.org/sefer-taharah"),
    (10, "Taharah", "טהרה", 2, "Parah Adumah", "פרה אדומה", 15, "Parah-Adumah", "https://tag613.org/sefer-taharah"),
    (10, "Taharah", "טהרה", 3, "Tumot Tzaraat", "טומאת צרעת", 16, "Tumas-Tzaraas", "https://tag613.org/sefer-taharah"),
    (10, "Taharah", "טהרה", 4, "Metamei Mishkav U'Moshav", "מטמאי משכב ומושב", 13, "MetameiMishkavUMoshav", "https://tag613.org/sefer-taharah"),
    (10, "Taharah", "טהרה", 5, "She'ar Avot HaTumah", "שאר אבות הטומאה", 20, "She'arAvosHatumah", "https://tag613.org/sefer-taharah"),
    (10, "Taharah", "טהרה", 6, "Tumot Ochlin", "טומאת אוכלין", 16, "TumasOchalin", "https://tag613.org/sefer-taharah"),
    (10, "Taharah", "טהרה", 7, "Kelim", "כלים", 28, "Keilim", "https://tag613.org/sefer-taharah"),
    (10, "Taharah", "טהרה", 8, "Mikvaot", "מקואות", 11, "Mikvaos", "https://tag613.org/sefer-taharah"),
    (11, "Nezikin", "נזיקין", 1, "Nizkei Mamon", "נזקי ממון", 14, "NizkeiMamon", "https://tag613.org/sefer-nezikin"),
    (11, "Nezikin", "נזיקין", 2, "Geneivah", "גניבה", 9, "Geneivah", "https://tag613.org/sefer-nezikin"),
    (11, "Nezikin", "נזיקין", 3, "Gezeilah and Aveidah", "גזילה ואבידה", 18, "Gezeilah-VaAvaida", "https://tag613.org/sefer-nezikin"),
    (11, "Nezikin", "נזיקין", 4, "Chovel U'Mazik", "חובל ומזיק", 8, "ChoveilUmazik", "https://tag613.org/sefer-nezikin"),
    (11, "Nezikin", "נזיקין", 5, "Rotzeach and Shemirat Nefesh", "רוצח ושמירת נפש", 13, "RotzeiachUshmirasNafesh", "https://tag613.org/sefer-nezikin"),
    (12, "Kinyan", "קנין", 1, "Mechirah", "מכירה", 30, "Mechirah", "https://tag613.org/sefer-kinyan"),
    (12, "Kinyan", "קנין", 2, "Zechiyah U'Matanah", "זכיה ומתנה", 12, "ZechiyaUmatana", "https://tag613.org/sefer-kinyan"),
    (12, "Kinyan", "קנין", 3, "Shecheinim", "שכנים", 14, "Shecheinim", "https://tag613.org/sefer-kinyan"),
    (12, "Kinyan", "קנין", 4, "Sheluchin and Shutafin", "שלוחין ושותפין", 10, "ShluchinVshutafin", "https://tag613.org/sefer-kinyan"),
    (12, "Kinyan", "קנין", 5, "Avadim", "עבדים", 9, "Avadim", "https://tag613.org/sefer-kinyan"),
    (13, "Mishpatim", "משפטים", 1, "Sechirut", "שכירות", 13, "Sechirus", "https://tag613.org/sefer-mishpatim"),
    (13, "Mishpatim", "משפטים", 2, "Sheelah U'Fikadon", "שאלה ופקדון", 8, "SheailaUfikadon", "https://tag613.org/sefer-mishpatim"),
    (13, "Mishpatim", "משפטים", 3, "Malveh VeLoveh", "מלוה ולוה", 27, "MalvehVeLoveh", "https://tag613.org/sefer-mishpatim"),
    (13, "Mishpatim", "משפטים", 4, "Toein VeNitan", "טוען ונטען", 16, "ToainVenitan", "https://tag613.org/sefer-mishpatim"),
    (13, "Mishpatim", "משפטים", 5, "Nachalot", "נחלות", 11, "Nechalos", "https://tag613.org/sefer-mishpatim"),
    (14, "Shoftim", "שופטים", 1, "Sanhedrin", "סנהדרין", 26, "Sanhedrin", "https://tag613.org/sefer-shoftim"),
    (14, "Shoftim", "שופטים", 2, "Eidus", "עדות", 22, "Eidus", "https://tag613.org/sefer-shoftim"),
    (14, "Shoftim", "שופטים", 3, "Mamrim", "ממרים", 7, "Mamrim", "https://tag613.org/sefer-shoftim"),
    (14, "Shoftim", "שופטים", 4, "Avel", "אבל", 14, "Avel", "https://tag613.org/sefer-shoftim"),
    (14, "Shoftim", "שופטים", 5, "Melachim", "מלכים", 12, "Melachim", "https://tag613.org/sefer-shoftim"),
]

ANCHOR_DATE = dt.date(2026, 12, 20)
# 1-based global index of the first chapter on ANCHOR_DATE (Sanhedrin 25).
# Kept as a cross-check: day_plan(ANCHOR_DATE) must give chapters 949-951.
ANCHOR_START = 949


def build_index():
    """Expand SETS into a 1-based list of chapter dicts; index 0 unused."""
    chapters = [None]
    for (book_no, book_en, book_he, set_no, set_en, set_he,
         n, token, page) in SETS:
        for ch in range(1, n + 1):
            chapters.append({
                "global": len(chapters),
                "book_no": book_no, "book_en": book_en, "book_he": book_he,
                "set_no": set_no, "set_en": set_en, "set_he": set_he,
                "chapter": ch, "token": token, "page": page,
            })
    return chapters


CHAPTERS = build_index()
TOTAL = len(CHAPTERS) - 1
assert TOTAL == 1005, f"chapter table totals {TOTAL}, expected 1005"


# ---------------------------------------------------------------------------
# Cycle model (verified 2026-12-20):
#  Chabad.org daily Rambam pages (3-chapter track):
#   Jan 7, 2027 = Melachim 10, 11, 12 (last chapter day of its cycle)
#   Jan 8, 2027 = Hakdamah; Jan 9 = Positive Mitzvot; Jan 10 = Negative
#   Mitzvot; Jan 11 = Overview of Mishneh Torah (four intro days)
#   Jan 12, 2027 = Yesodei HaTorah 1, 2, 3 (first chapter day, new cycle)
#   Jan 13, 2027 = Yesodei HaTorah 4, 5, 6
#  Derekh Learning monthly calendars (derekhlearning.com/calendar/
#  daily-rambam-3-chapters/2027/<month>) — every month of 2027 except
#  April and October, whose pages would not render on Dec 20, 2026
#  (those two months are covered by the chapter table + continuity with
#  the months either side): the cycle starting Jan 12, 2027 ends
#  Dec 12, 2027 = Melachim 10-12; intro Dec 13-16, 2027; next cycle
#  starts Dec 17, 2027 = Yesodei 1-3. Dec 20, 2026 = Sanhedrin 25, 26 +
#  Eidus 1 (anchor, unchanged).
# One cycle = 339 days: 335 chapter days (3 chapters each, 1,005 total)
# followed by the 4 intro days. Every cycle has the same shape; there is
# no single-chapter day and nothing alternates. (An earlier 338-day model
# with alternating single-chapter days was wrong: it put Melachim 12 alone
# on Dec 11, 2027 and the intro days on Dec 12-15, a day early, and it
# omitted Seder Tefilos, so from Feb 11, 2027 it would have published
# Shabbat 1 where the real calendar has Seder Tefilos 1 and stayed five
# chapters ahead thereafter.)
# LAST_VERIFIED marks the last date checked against an outside source;
# `check` warns for later dates.
# ---------------------------------------------------------------------------
CYCLE_LEN = 339
CYCLE_START = dt.date(2027, 1, 12)  # first chapter day of a cycle (Yesodei 1-3)
LAST_VERIFIED = dt.date(2027, 12, 17)
INTRO_DAYS = [
    # (key, English label, Hebrew label or None)
    ("hakdamah", "Hakdamah (Transmission of the Oral Law)", "הקדמה"),
    ("positive", "Positive Mitzvot", "מצות עשה"),
    ("negative", "Negative Mitzvot", "מצות לא תעשה"),
    ("overview", "Overview of Mishneh Torah", None),
]
MADA_PAGE = "https://tag613.org/%D7%A8%D7%9E%D7%91%22%D7%9D-%D7%9E%D7%93%D7%A2"


def day_plan(d):
    """What is studied on date d (datetime.date).

    Returns {'kind': 'intro', 'intro': key, 'label_en': ..., 'label_he': ...,
    'cycle': n, 'day': m} for an intro day, or {'kind': 'chapters',
    'chapters': [chapter dicts], 'cycle': n, 'day': m} for a chapter day.
    Cycle 0 is the cycle whose first chapter day is 2027-01-12; negative
    indices are earlier cycles. Within a cycle, day 0-334 are chapter days
    (globals 3*day+1 .. 3*day+3) and day 335-338 are the intro days.
    """
    delta = (d - CYCLE_START).days
    cycle, day = divmod(delta, CYCLE_LEN)
    if day >= 335:
        key, en, he = INTRO_DAYS[day - 335]
        return {"kind": "intro", "intro": key, "label_en": en, "label_he": he,
                "cycle": cycle, "day": day}
    start = 3 * day + 1
    chapters = [CHAPTERS[start + i] for i in range(3)]
    return {"kind": "chapters", "chapters": chapters, "cycle": cycle, "day": day}


def chapters_for_date(d):
    """The chapters for date d; raises ValueError on an intro day."""
    plan = day_plan(d)
    if plan["kind"] != "chapters":
        raise ValueError(f"{d} is an intro day ({plan['label_en']}), not a chapter day")
    return plan["chapters"]


def chapter_label(ch):
    return f"Hilchot {ch['set_en']} {ch['chapter']}"


def construct_url(ch):
    fname = (f"Rambam-{ch['book_no']:02d}-{ch['set_no']:02d}-{ch['chapter']:02d}-"
             f"{ch['book_en']}-{ch['token']}-{ch['chapter']:02d}.mp3")
    return WSIMG + fname


def http_get(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def url_ok(url, timeout=15):
    """HEAD the URL; fall back to a 1-byte range GET if HEAD is refused."""
    for method in ("HEAD", "GET"):
        try:
            req = urllib.request.Request(url, headers=UA, method=method)
            if method == "GET":
                req.add_header("Range", "bytes=0-0")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                if r.status in (200, 206):
                    return True
        except Exception:
            continue
    return False


# tag613 pages link their MP3s both as full https:// URLs (daily page) and
# as protocol-relative // URLs (sefer pages); filenames also vary mid-set
# (e.g. Hakdamah 01-06 use Rambam-01--00-.., 07-09 use Rambam-01-00-..).
# Always scrape the real hrefs and normalize; never trust a constructed URL.
WSIMG_HREF_RE = re.compile(r'(?:https:)?//img1\.wsimg\.com[^"\'\s<>]+\.mp3[^"\'\s<>]*')


def norm_wsimg(href):
    return href if href.startswith("http") else "https:" + href


def daily_page_urls(d):
    """Parse tag613.org/rambam for the 3 MP3 hrefs listed under date d.

    Returns [url, url, url] or None if the date/section is not on the page.
    The page lists ~11 days ending today, so this is the ground truth for
    recent dates; older/future dates fall back to constructed URLs.
    """
    try:
        page_html = http_get(TAG613_DAILY).decode("utf-8", "replace")
    except Exception as e:
        print(f"  daily page fetch failed: {e}", file=sys.stderr)
        return None
    heading = d.strftime("%B %-d, %Y") if os.name != "nt" else d.strftime("%B %d, %Y").replace(" 0", " ")
    # The page writes e.g. "December 20, 2026 / י׳ טבת תשפ״ז". Find it, then
    # take the next 3 mp3 hrefs after it.
    idx = page_html.find(heading)
    if idx == -1:
        return None
    # The listing is served HTML-escaped (&lt;a href=&quot;https://...mp3&quot;&gt;),
    # so unescape before matching: otherwise the href regex runs past the
    # closing quote and returns a mangled URL that 404s (broke Dec 22, 2026).
    segment = html.unescape(page_html[idx: idx + 6000])
    hrefs = [norm_wsimg(h) for h in WSIMG_HREF_RE.findall(segment)]
    if len(hrefs) >= 3:
        return hrefs[:3]
    return None


def sefer_page_url(ch):
    """Last resort: scrape the book's sefer page for this chapter's href."""
    try:
        page_html = html.unescape(http_get(ch["page"]).decode("utf-8", "replace"))
    except Exception as e:
        print(f"  sefer page fetch failed: {e}", file=sys.stderr)
        return None
    pat = (r'(?:https:)?//img1\.wsimg\.com[^"\'\s<>]*Rambam-%02d--?%02d-%02d-[^"\'\s<>]*\.mp3[^"\'\s<>]*'
           % (ch["book_no"], ch["set_no"], ch["chapter"]))
    m = re.search(pat, page_html)
    return norm_wsimg(m.group(0)) if m else None


def resolve_source_urls(d, chapters):
    """Resolve the 3 source MP3 URLs for a date, verifying each one."""
    urls = daily_page_urls(d)
    if urls and len(urls) >= 3 and all(url_ok(u) for u in urls[:3]):
        print("  source URLs from tag613.org/rambam daily listing (verified)")
        return urls[:3]
    if urls:
        print("  daily-page URLs failed verification; constructing URLs (will verify)")
    else:
        print("  date not on the daily page; constructing URLs (will verify)")
    out = []
    for ch in chapters:
        url = construct_url(ch)
        if url_ok(url):
            out.append(url)
            continue
        print(f"  constructed URL failed for {chapter_label(ch)}; trying sefer page")
        url2 = sefer_page_url(ch)
        if url2 and url_ok(url2):
            out.append(url2)
        else:
            raise RuntimeError(f"could not resolve a working MP3 URL for {chapter_label(ch)}")
    return out


def intro_page_urls():
    """Scrape the Mada sefer page's Introduction section for its MP3 hrefs.

    Returns (hakdamah_urls[9], listing_urls[3]) in page order, or None if
    the section/links cannot be found. The page lists the Hakdamah (9 files,
    Rambam-01-00-01..09-Mada-Hakdama01..09) then 'Listing of Mitzvot'
    Parts 1-3, in the Hakdamah's own order: positive mitzvot, negative
    mitzvot, overview — which is the order of the Jan 9/10/11 intro days.
    Prefer these real hrefs over constructed filenames.
    """
    try:
        page_html = html.unescape(http_get(MADA_PAGE).decode("utf-8", "replace"))
    except Exception as e:
        print(f"  Mada page fetch failed: {e}", file=sys.stderr)
        return None
    idx = page_html.find("Hakdama01")
    if idx == -1:
        return None
    hrefs = [norm_wsimg(h) for h in WSIMG_HREF_RE.findall(page_html)]
    seen, uniq = set(), []
    for h in hrefs:
        base = h.split("?")[0]
        if base not in seen:
            seen.add(base)
            uniq.append(h)
    # The Introduction section is first on the page: 9 Hakdamah files then
    # the 3 'Listing of Mitzvot' files. Anchor on the first Hakdamah link
    # rather than a fixed-size slice (link blocks are long).
    start = next((i for i, h in enumerate(uniq) if "Hakdama01" in h), None)
    if start is None:
        return None
    intro = uniq[start:start + 12]
    if len(intro) < 12:
        return None
    if not all("Hakdama" in h for h in intro[:9]):
        return None
    if not all("Listing" in h for h in intro[9:12]):
        return None
    return intro[:9], intro[9:12]


def resolve_intro_urls(plan):
    """Resolve the source MP3 URLs for an intro day. Returns [urls] or None.

    Hakdamah: all 9 files (the whole introduction is one episode). Positive /
    Negative / Overview: Listing of Mitzvot Parts 1 / 2 / 3 in that order.
    Returns None when the audio cannot be found or verified — the caller
    reports the day as no-episode rather than inventing audio. The tag613
    daily page is NOT used here: it lists only 3 hrefs per date, which
    would truncate the 9-file Hakdamah.
    """
    found = intro_page_urls()
    if plan["intro"] == "hakdamah":
        if found:
            urls = found[0]
        else:
            print("  Mada page scrape failed; constructing Hakdamah URLs (will verify)")
            # The site itself mixes Rambam-01--00-.. (files 01-06) and
            # Rambam-01-00-.. (files 07-09); try both per file.
            urls = []
            for n in range(1, 10):
                for sep in ("--", "-"):
                    cand = WSIMG + f"Rambam-01{sep}00-{n:02d}-Mada-Hakdama{n:02d}.mp3"
                    if url_ok(cand):
                        urls.append(cand)
                        break
                else:
                    return None
        ok = [u for u in urls if url_ok(u)]
        return ok if len(ok) == 9 else None
    part = {"positive": 0, "negative": 1, "overview": 2}[plan["intro"]]
    if found and url_ok(found[1][part]):
        return [found[1][part]]
    return None


def download(url, path):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=120) as r, open(path, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
    return os.path.getsize(path)


def probe_duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", path], capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def stitch(files, out_path, bitrate="64k"):
    """Concatenate chapter MP3s into one episode; re-encode to mono speech."""
    with open("/tmp/rambam-concat.txt", "w") as f:
        for p in files:
            f.write(f"file '{os.path.abspath(p)}'\n")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
         "-i", "/tmp/rambam-concat.txt", "-c:a", "libmp3lame",
         "-b:a", bitrate, "-ac", "1", out_path],
        check=True)


def load_manifest():
    if os.path.exists(MANIFEST):
        with open(MANIFEST) as f:
            return json.load(f)
    return {"episodes": []}


def save_manifest(m):
    with open(MANIFEST, "w") as f:
        json.dump(m, f, indent=2, ensure_ascii=False)


def episode_title(d, chapters):
    parts = []
    for ch in chapters:
        parts.append(f"{ch['set_en']} {ch['chapter']}")
    return f"{d.strftime('%b %-d, %Y')} · " + ", ".join(parts)


def episode_description(d, chapters):
    lines = [f"Hilchot {ch['set_en']} {ch['chapter']} (Sefer {ch['book_en']})"
             for ch in chapters]
    heb = " · ".join(f"הלכות {ch['set_he']} פרק {ch['chapter']}" for ch in chapters)
    return ("Daily Rambam — 3 chapters a day, read aloud in Hebrew by Rabbi "
            "Chaim Baruch Alevsky.\nToday: " + "; ".join(lines) + ".\n" + heb +
            "\nRecordings by Rabbi Chaim Baruch Alevsky, TAG613 / Tools for Torah "
            "(tag613.org/rambam). Private feed — not for distribution.")


def intro_title(d, plan):
    return f"{d.strftime('%b %-d, %Y')} · {plan['label_en']}"


def intro_description(plan):
    heb = f"\n{plan['label_he']}" if plan.get("label_he") else ""
    return ("Daily Rambam — " + plan["label_en"] + ", read aloud in Hebrew by "
            "Rabbi Chaim Baruch Alevsky." + heb +
            "\nRecordings by Rabbi Chaim Baruch Alevsky, TAG613 / Tools for Torah "
            "(tag613.org/rambam). Private feed — not for distribution.")


def rfc2822(d):
    """pubDate for date d, 05:00 America/New_York (EST in Dec; EDT in summer)."""
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("America/New_York")
        aware = dt.datetime(d.year, d.month, d.day, 5, 0, tzinfo=tz)
    except Exception:
        aware = dt.datetime(d.year, d.month, d.day, 5, 0,
                            tzinfo=dt.timezone(dt.timedelta(hours=-5)))
    from email.utils import format_datetime
    return format_datetime(aware)


def cmd_episode(args):
    d = dt.date.fromisoformat(args.date)
    plan = day_plan(d)
    os.makedirs(AUDIO_DIR, exist_ok=True)
    os.makedirs(EPISODES_DIR, exist_ok=True)
    if plan["kind"] == "intro":
        print(f"{d}: INTRO — {plan['label_en']}")
        urls = resolve_intro_urls(plan)
        if not urls:
            print(f"NO-EPISODE: {d} ({plan['label_en']}) — no intro audio found "
                  "on tag613; nothing built, nothing recorded.", file=sys.stderr)
            sys.exit(2)
        title = intro_title(d, plan)
        desc = intro_description(plan)
        extra = {"kind": "intro", "intro": plan["intro"],
                 "label_en": plan["label_en"], "label_he": plan["label_he"]}
    else:
        chapters = plan["chapters"]
        print(f"{d}: " + "; ".join(chapter_label(c) for c in chapters))
        urls = resolve_source_urls(d, chapters)
        title = episode_title(d, chapters)
        desc = episode_description(d, chapters)
        extra = {"kind": "chapters",
                 "chapters": [{k: c[k] for k in ("book_en", "book_he", "set_en", "set_he", "chapter")}
                              for c in chapters]}
    for url in urls:
        name = os.path.basename(url.split("?")[0])
        path = os.path.join(AUDIO_DIR, name)
        if os.path.exists(path) and os.path.getsize(path) > 100_000:
            print(f"  have {name} ({os.path.getsize(path):,} bytes)")
        else:
            print(f"  downloading {name} ...")
            download(url, path)
            print(f"    -> {os.path.getsize(path):,} bytes")
    local = [os.path.join(AUDIO_DIR, os.path.basename(u.split("?")[0])) for u in urls]
    if args.mode == "chapters" and plan["kind"] == "chapters":
        manifest = load_manifest()
        entry = {"date": d.isoformat(), "mode": "chapters",
                 "source_urls": urls, **extra}
        manifest["episodes"] = [e for e in manifest["episodes"] if e["date"] != d.isoformat()]
        manifest["episodes"].append(entry)
        manifest["episodes"].sort(key=lambda e: e["date"])
        save_manifest(manifest)
        print("recorded chapters-mode entry (no local episode file)")
        return
    if args.mode == "chapters":
        print("  --mode chapters does not apply to intro days; stitching instead")
    out_path = os.path.join(EPISODES_DIR, f"{d.isoformat()}.mp3")
    print(f"  stitching -> {out_path} (64k mono)")
    stitch(local, out_path)
    dur = probe_duration(out_path)
    size = os.path.getsize(out_path)
    total = sum(probe_duration(p) for p in local)
    print(f"  stitched: {dur:.2f}s, {size:,} bytes (parts sum {total:.2f}s)")
    print(f"  title: {title}")
    manifest = load_manifest()
    entry = {"date": d.isoformat(), "mode": "stitched", "file": f"{d.isoformat()}.mp3",
             "duration": round(dur, 2), "size": size,
             "source_urls": urls, **extra}
    manifest["episodes"] = [e for e in manifest["episodes"] if e["date"] != d.isoformat()]
    manifest["episodes"].append(entry)
    manifest["episodes"].sort(key=lambda e: e["date"])
    save_manifest(manifest)
    print("  manifest updated")


def cmd_feed(args):
    base = args.base_url
    if not base.endswith("/"):
        base += "/"
    manifest = load_manifest()
    eps = manifest["episodes"]
    if args.keep_days:
        cutoff = (dt.date.today() - dt.timedelta(days=args.keep_days)).isoformat()
        eps = [e for e in eps if e["date"] >= cutoff]
    eps.sort(key=lambda e: e["date"])

    rss = ET.Element("rss", {"version": "2.0",
                             "xmlns:itunes": "http://www.itunes.com/dtds/podcast-1.0.dtd",
                             "xmlns:atom": "http://www.w3.org/2005/Atom"})
    ch = ET.SubElement(rss, "channel")
    ET.SubElement(ch, "title").text = "Daily Rambam — 3 Chapters a Day | Rabbi Chaim Baruch Alevsky"
    ET.SubElement(ch, "link").text = TAG613_DAILY
    ET.SubElement(ch, "description").text = (
        "The daily Rambam (Mishneh Torah), three chapters a day, read aloud in "
        "Hebrew by Rabbi Chaim Baruch Alevsky. A private feed for personal "
        "listening. Recordings by Rabbi Chaim Baruch Alevsky, TAG613 / Tools "
        "for Torah (tag613.org/rambam).")
    ET.SubElement(ch, "language").text = "he"
    ET.SubElement(ch, "copyright").text = "Recordings © TAG613 / Tools for Torah"
    ET.SubElement(ch, "itunes:author").text = "Rabbi Chaim Baruch Alevsky"
    ET.SubElement(ch, "itunes:summary").text = (
        "Daily Rambam — 3 chapters a day, read aloud in Hebrew by Rabbi Chaim "
        "Baruch Alevsky. Private feed.")
    ET.SubElement(ch, "itunes:explicit").text = "false"
    ET.SubElement(ch, "itunes:type").text = "episodic"
    cat = ET.SubElement(ch, "itunes:category", {"text": "Religion & Spirituality"})
    ET.SubElement(cat, "itunes:category", {"text": "Judaism"})
    ET.SubElement(ch, "atom:link", {"href": base + "feed.xml", "rel": "self",
                                    "type": "application/rss+xml"})

    for e in eps:
        d = dt.date.fromisoformat(e["date"])
        if e.get("kind") == "intro":
            # Intro day: one stitched episode (Hakdamah / mitzvot list / overview).
            item = ET.SubElement(ch, "item")
            ET.SubElement(item, "title").text = (
                f"{d.strftime('%b %-d, %Y')} · {e['label_en']}")
            ET.SubElement(item, "description").text = intro_description(
                {"label_en": e["label_en"], "label_he": e.get("label_he")})
            ET.SubElement(item, "pubDate").text = rfc2822(d)
            enc_url = base + "episodes/" + e["file"]
            ET.SubElement(item, "guid", {"isPermaLink": "true"}).text = enc_url
            ET.SubElement(item, "enclosure", {"url": enc_url,
                                              "length": str(e["size"]),
                                              "type": "audio/mpeg"})
            ET.SubElement(item, "itunes:duration").text = str(int(round(e["duration"])))
            ET.SubElement(item, "itunes:explicit").text = "false"
            continue
        chs = e["chapters"]
        if e["mode"] == "stitched":
            # Only create the parent <item> in stitched mode. (Chapters mode
            # used to create it here too and leave it empty, producing a
            # phantom 4th item and crashing the validation below.)
            item = ET.SubElement(ch, "item")
            title = episode_title(d, chs)
            enc_url = base + "episodes/" + e["file"]
            enc_len = str(e["size"])
            dur = e["duration"]
            desc = episode_description(d, chs)
            ET.SubElement(item, "title").text = title
            ET.SubElement(item, "description").text = desc
            ET.SubElement(item, "pubDate").text = rfc2822(d)
            ET.SubElement(item, "guid", {"isPermaLink": "true"}).text = enc_url
            ET.SubElement(item, "enclosure", {"url": enc_url, "length": enc_len,
                                              "type": "audio/mpeg"})
            ET.SubElement(item, "itunes:duration").text = str(int(round(dur)))
            ET.SubElement(item, "itunes:explicit").text = "false"
        else:
            # chapters mode: one item per chapter, enclosure = source MP3
            for c, url in zip(chs, e["source_urls"]):
                sub = ET.SubElement(ch, "item")
                ET.SubElement(sub, "title").text = (
                    f"{d.strftime('%b %-d, %Y')} · Hilchot {c['set_en']} {c['chapter']}")
                ET.SubElement(sub, "description").text = (
                    f"Daily Rambam — Hilchot {c['set_en']} {c['chapter']} "
                    f"(Sefer {c['book_en']}), read aloud in Hebrew by Rabbi "
                    f"Chaim Baruch Alevsky. הלכות {c['set_he']} פרק {c['chapter']}.")
                ET.SubElement(sub, "pubDate").text = rfc2822(d)
                ET.SubElement(sub, "guid", {"isPermaLink": "true"}).text = url
                ET.SubElement(sub, "enclosure", {"url": url, "length": "0",
                                                  "type": "audio/mpeg"})
                ET.SubElement(sub, "itunes:explicit").text = "false"

    tree = ET.ElementTree(rss)
    ET.indent(tree, space="  ")
    out = args.out
    tree.write(out, encoding="utf-8", xml_declaration=True)
    print(f"wrote {out} with {len(eps)} episode(s)")
    # Validate: re-parse and report.
    parsed = ET.parse(out)
    items = parsed.getroot().find("channel").findall("item")
    print(f"validated: well-formed XML, {len(items)} <item> entries")
    for it in items:
        print("  -", it.findtext("title"), "|",
              it.find("enclosure").get("url"))


def cmd_check(args):
    d = dt.date.fromisoformat(args.date)
    plan = day_plan(d)
    if plan["kind"] == "intro":
        print(f"{d}: INTRO — {plan['label_en']} (cycle {plan['cycle']}, day {plan['day']})")
        urls = resolve_intro_urls(plan)
        if urls:
            print("  intro audio URLs (Mada sefer page):")
            for u in urls:
                print(f"    {u}")
        else:
            print("  NO EPISODE — no intro audio found on tag613 for this day")
    else:
        chapters = plan["chapters"]
        print(f"{d}:")
        for c in chapters:
            print(f"  {chapter_label(c)} (Sefer {c['book_en']}, global #{c['global']})")
            print(f"    constructed: {construct_url(c)}")
        urls = daily_page_urls(d)
        if urls:
            print("  daily-page URLs (ground truth):")
            for u in urls:
                print(f"    {u}")
        else:
            print("  (date not on tag613 daily page; would use constructed URLs)")
    if d > LAST_VERIFIED:
        print(f"  note: {d} is past the last Chabad.org-verified date "
              f"({LAST_VERIFIED}); the cycle pattern here is extrapolated — "
              "verify against Chabad.org")


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    pe = sub.add_parser("episode", help="build one day's episode")
    pe.add_argument("--date", required=True)
    pe.add_argument("--mode", choices=["stitched", "chapters"], default="stitched")
    pe.set_defaults(fn=cmd_episode)
    pf = sub.add_parser("feed", help="(re)generate feed.xml from the manifest")
    pf.add_argument("--base-url", required=True)
    pf.add_argument("--out", default=os.path.join(BASE_DIR, "feed.xml"))
    pf.add_argument("--keep-days", type=int, default=0)
    pf.set_defaults(fn=cmd_feed)
    pc = sub.add_parser("check", help="print chapters + URLs for a date")
    pc.add_argument("--date", required=True)
    pc.set_defaults(fn=cmd_check)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
