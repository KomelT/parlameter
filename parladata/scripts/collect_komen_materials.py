"""Collect Komen archive attachments without writing to Parladata.

An attachment is assigned only under an exact numbered agenda heading on the
municipal page. Keep reviewed assignments from the current snapshot when the
HTML layout is ambiguous. Run with --output to write a candidate JSON file.
"""

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.request import urlopen

ROOT = "https://www.komen.si/"
DIRECTORY = Path(__file__).parent
ATTACHMENT_ID = re.compile(r"/(\d{12,})/?$")
AGENDA_ITEM = re.compile(r"^(\d+)[.)]\s+(.+)$")
AGENDA_START = re.compile(r"^(?:(?:predlagani|predlog)\s+)?dnevni\s+red\s*:?$", re.I)
FINAL_GENERAL = {"vprašanja", "pobude", "odgovori", "razno"}
SESSION_DOCUMENT = re.compile(r"^(sklic|zapisnik|osnutek zapisnika|razširitev dnevnega reda)\b", re.I)
AMENDED_MATERIAL = re.compile(
    r"^(dopolnjeni|popravljeni|spremenjeni) predlog(?:\s+\d{1,2}\.\s*\d{1,2}\.\s*\d{4})?$",
    re.I,
)


def official_url(url, path_prefix):
    parts = urlsplit(url)
    return (
        parts.scheme == "https"
        and parts.netloc == "www.komen.si"
        and parts.path.startswith(path_prefix)
    )


def attachment_id(url):
    if official_url(url, "/mma/") and (match := ATTACHMENT_ID.search(urlsplit(url).path)):
        return match[1]
    return None


def clean_text(value):
    return " ".join(value.split())


def title_key(value):
    return re.findall(r"\w+", value.casefold())


@dataclass
class Block:
    text: str
    links: list = field(default_factory=list)
    boundary: bool = False


class NewsBlocks(HTMLParser):
    """Follow only the municipal article content, not links in navigation."""

    line_tags = {"p", "li", "div", "h1", "h2", "h3", "h4", "h5", "h6", "br", "hr", "tr"}

    def __init__(self):
        super().__init__()
        self.depth = 0
        self.blocks = []
        self.text = []
        self.links = []
        self.anchor = None
        self.anchor_text = []

    def flush(self, boundary=False):
        text = clean_text("".join(self.text))
        if text or self.links or boundary:
            self.blocks.append(Block(text, self.links, boundary))
        self.text = []
        self.links = []

    def handle_starttag(self, tag, raw_attrs):
        attrs = dict(raw_attrs)
        if not self.depth:
            if tag == "div" and "news-content" in attrs.get("class", "").split():
                self.depth = 1
            return
        if tag in self.line_tags and self.anchor is None:
            self.flush(tag == "hr")
        if tag == "div":
            self.depth += 1
        elif tag == "a":
            url = urljoin(ROOT, attrs.get("href", ""))
            if attachment_id(url):
                self.anchor = url
                self.anchor_text = []

    def handle_endtag(self, tag):
        if not self.depth:
            return
        if tag == "a" and self.anchor is not None:
            name = clean_text("".join(self.anchor_text)) or urlsplit(self.anchor).path.split("/")[2]
            self.links.append((self.anchor, name))
            self.anchor = None
        if tag in self.line_tags and self.anchor is None:
            self.flush()
        if tag == "div":
            self.depth -= 1

    def handle_data(self, text):
        if self.depth:
            (self.anchor_text if self.anchor is not None else self.text).append(text)


def extract_materials(html, agenda, reviewed=(), existing_sources=()):
    parser = NewsBlocks()
    parser.feed(html)
    parser.close()
    keys = [title_key(title) for title in agenda]
    previous = {attachment_id(row["url"]): row for row in reviewed}
    source_urls = {
        attachment_id(row["url"]): row["url"] for row in existing_sources
    }
    rows = {}
    inferred = {}
    order = None
    high_water = 0
    in_agenda = False
    for block in parser.blocks:
        if block.boundary:
            in_agenda = False
            order = None
        if AGENDA_START.fullmatch(block.text):
            in_agenda = True
            high_water = 0
        if block.text:
            is_minutes_subitem = (
                order is not None
                and "zapisnikov" in keys[order - 1]
                and block.text.startswith(("- ", "– ", "• "))
            )
            if not is_minutes_subitem and not AMENDED_MATERIAL.fullmatch(block.text):
                order = None
            if heading := AGENDA_ITEM.fullmatch(block.text):
                number = int(heading[1])
                if number == 1 and keys and "".join(title_key(heading[2])) == "".join(keys[0]):
                    in_agenda = True
                if (
                    in_agenda
                    and high_water < number <= len(keys)
                    and "".join(title_key(heading[2])) == "".join(keys[number - 1])
                ):
                    high_water = number
                    if number < len(keys) or not (FINAL_GENERAL & set(keys[-1])):
                        order = number
        for url, name in block.links:
            if (
                order == len(keys)
                and SESSION_DOCUMENT.match(name)
                and not re.search(r"odbora|komisije|KMVVI|SPK", name, re.I)
            ):
                # A session document after the final item is not its attachment.
                order = None
            key = attachment_id(url)
            row = rows.setdefault(
                key,
                {
                    "url": source_urls.get(key) or previous.get(key, {}).get("url") or url,
                    "name": name,
                    "note": "Priponka uradne objave seje",
                },
            )
            if order is not None:
                inferred.setdefault(key, set()).add(order)
            if assignment := previous.get(key, {}).get("agenda_order"):
                if not 1 <= assignment <= len(keys):
                    raise ValueError(f"Invalid reviewed agenda number for {url}")
                row["agenda_order"] = assignment
    if not rows:
        raise ValueError("No attachments found in official article")
    for key, orders in inferred.items():
        if len(orders) == 1:
            rows[key].setdefault("agenda_order", orders.pop())
    missing = previous.keys() - rows.keys()
    if missing:
        raise ValueError(f"Previously recorded attachments missing: {sorted(missing)}")
    return list(rows.values())


def collect(entry, previous):
    gov_id = entry["gov_id"]
    prefix = f"/novice/seje-obcinskega-sveta/{gov_id}/"
    notice = next(source["url"] for source in entry["sources"] if official_url(source["url"], prefix))
    with urlopen(notice, timeout=25) as response:
        if not official_url(response.url, prefix):
            raise ValueError(f"Unexpected archive redirect: {response.url}")
        html = response.read().decode(response.headers.get_content_charset() or "utf-8")
    return gov_id, extract_materials(html, entry["agenda"], previous.get(gov_id, []), entry["sources"])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, help="Write the candidate snapshot here")
    args = cli.parse_args()
    entries = json.loads((DIRECTORY / "komen_sessions_2022_2026.json").read_text(encoding="utf-8"))
    snapshot = DIRECTORY / "komen_materials_2022_2026.json"
    previous = json.loads(snapshot.read_text(encoding="utf-8")) if snapshot.exists() else {}
    with ThreadPoolExecutor(max_workers=4) as executor:
        data = dict(executor.map(lambda entry: collect(entry, previous), entries))
    if args.output:
        args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    attachments = [row for rows in data.values() for row in rows]
    assigned = sum("agenda_order" in row for row in attachments)
    print(f"{len(data)} sessions, {len(attachments)} attachments, {assigned} assigned to agenda items")


if __name__ == "__main__":
    main()
