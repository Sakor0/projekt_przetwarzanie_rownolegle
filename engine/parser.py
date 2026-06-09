"""
BeautifulSoup-based extractors for 5 data groups:
  1. Email addresses
  2. Phone numbers
  3. Postal/correspondence addresses
  4. Social media profiles
  5. Hyperlinks (internal + external)
"""

import re
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup

# ── 1. Email addresses ────────────────────────────────────────────────────────

_EMAIL_RE = re.compile(
    r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"
)

def extract_emails(soup: BeautifulSoup, base_url: str) -> list[str]:
    found = set()
    for tag in soup.find_all("a", href=re.compile(r"^mailto:", re.I)):
        addr = tag["href"].split("mailto:")[-1].split("?")[0].strip()
        if addr:
            found.add(addr.lower())
    for match in _EMAIL_RE.finditer(soup.get_text(" ")):
        found.add(match.group().lower())
    return sorted(found)


# ── 2. Phone numbers ─────────────────────────────────────────────────────────

_PHONE_PATTERNS = [
    re.compile(r"\+\d{1,3}[\s\-]?\(?\d{1,4}\)?[\s\-]?\d{3,4}[\s\-]?\d{3,4}[\s\-]?\d{0,4}"),
    re.compile(r"\b\(?\d{2,4}\)?[\s.\-]?\d{3,4}[\s.\-]?\d{3,4}\b"),
    re.compile(r"\b\d{3}[\s\-]?\d{3}[\s\-]?\d{3}\b"),
]

def extract_phones(soup: BeautifulSoup) -> list[str]:
    text = soup.get_text(" ")
    found = set()
    for tel_tag in soup.find_all("a", href=re.compile(r"^tel:", re.I)):
        num = tel_tag["href"].replace("tel:", "").strip()
        if num:
            found.add(num)
    for pattern in _PHONE_PATTERNS:
        for m in pattern.finditer(text):
            candidate = m.group().strip()
            if len(re.sub(r"\D", "", candidate)) >= 7:
                found.add(candidate)
    return sorted(found)


# ── 3. Postal / correspondence addresses ─────────────────────────────────────

_POSTCODE_RE = re.compile(
    r"(\d{2}-\d{3})"                      # PL  00-000
    r"|(\b\d{5}(?:-\d{4})?\b)"            # US  90210 / 90210-1234
    r"|([A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2})"  # UK  SW1A 1AA
)

def extract_addresses(soup: BeautifulSoup) -> list[str]:
    found = []
    seen = set()

    def _add(text: str):
        text = " ".join(text.split())
        if text and text not in seen and len(text) > 5:
            seen.add(text)
            found.append(text)

    for tag in soup.find_all("address"):
        _add(tag.get_text(" ", strip=True))

    for tag in soup.find_all(
        attrs={"class": re.compile(r"address|contact|location", re.I)}
    ):
        _add(tag.get_text(" ", strip=True))

    for tag in soup.find_all(
        attrs={"itemprop": re.compile(r"address|streetAddress|postalCode", re.I)}
    ):
        _add(tag.get_text(" ", strip=True))

    text = soup.get_text(" ")
    for m in _POSTCODE_RE.finditer(text):
        start = max(0, m.start() - 80)
        end = min(len(text), m.end() + 40)
        snippet = text[start:end].strip()
        _add(snippet)

    return found


# ── 4. Social media profiles ─────────────────────────────────────────────────

_SOCIAL_PATTERNS = {
    "facebook":  re.compile(r"facebook\.com/(?!sharer|share|tr\b|policy|legal|help|pages/category)", re.I),
    "twitter":   re.compile(r"(twitter|x)\.com/(?!intent|share|home|search)", re.I),
    "instagram": re.compile(r"instagram\.com/", re.I),
    "linkedin":  re.compile(r"linkedin\.com/(in|company|school)/", re.I),
    "youtube":   re.compile(r"youtube\.com/(channel|c/|user/|@)", re.I),
    "github":    re.compile(r"github\.com/[^/]+/?$", re.I),
    "tiktok":    re.compile(r"tiktok\.com/@", re.I),
}

def extract_social_media(soup: BeautifulSoup) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {k: [] for k in _SOCIAL_PATTERNS}
    for tag in soup.find_all("a", href=True):
        href = tag["href"]
        for platform, pattern in _SOCIAL_PATTERNS.items():
            if pattern.search(href) and href not in result[platform]:
                result[platform].append(href)
    return {k: v for k, v in result.items() if v}


# ── 5. Hyperlinks ─────────────────────────────────────────────────────────────

def extract_links(soup: BeautifulSoup, base_url: str, limit: int = 100) -> dict:
    internal, external = [], []
    base_domain = urlparse(base_url).netloc

    for tag in soup.find_all("a", href=True):
        href = tag["href"].strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        absolute = urljoin(base_url, href)
        parsed = urlparse(absolute)
        if parsed.scheme not in ("http", "https"):
            continue
        if parsed.netloc == base_domain:
            if absolute not in internal:
                internal.append(absolute)
        else:
            if absolute not in external:
                external.append(absolute)

    return {
        "internal": internal[:limit],
        "external": external[:limit],
    }


# ── Public API ────────────────────────────────────────────────────────────────

def parse_page(html: str, url: str, title: str = "") -> dict:
    soup = BeautifulSoup(html, "html.parser")
    if not title:
        title_tag = soup.find("title")
        title = title_tag.get_text(strip=True) if title_tag else ""

    return {
        "url": url,
        "title": title,
        "emails": extract_emails(soup, url),
        "phones": extract_phones(soup),
        "addresses": extract_addresses(soup),
        "social_media": extract_social_media(soup),
        "links": extract_links(soup, url),
    }
