"""Serves W3C's "Before and After Demonstration" locally: a small city website that W3C built twice, once full of
accessibility problems and once repaired, with numbered notes that document every problem.

    python -m personatest.w3c_site        # downloads W3C's archive once (0.6 MB) into w3c_demo/

https://www.w3.org/WAI/demos/bad/ - Copyright 2012 W3C (MIT, ERCIM, Keio). The archive is not part of this
repository and is never changed: pages are read from it and adapted while they are being served.
What is adapted, and why:

- W3C's own frame around the demo (banner, links to the reports, footer) is left out, and so are "[Inaccessible ...
  Page]" in the title and "before"/"after" in the address. They would tell a tester which version it is looking at.
- Links to other websites lead to the demo's own "end of the demo" page, so that no session leaves the demo.
- In the repaired version the chart on the news page points to a wrong address and is broken on W3C's own site too. It is
  served from where the picture really is, so that nobody is blamed for reporting (or missing) that.
- The survey form is answered by PHP code in the original. `answer_survey` does the same in Python. One thing differs:
  a survey that was accepted ends at survey.php?sent=1, so that the test can tell that it worked.
"""

from __future__ import annotations

import hashlib
import html
import io
import mimetypes
import re
import threading
import urllib.request
import zipfile
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ARCHIVE = Path(__file__).resolve().parent.parent / "w3c_demo" / "bad.zip"
URL = "https://www.w3.org/WAI/demos/bad/bad.zip"
SHA256 = "fd538ed4a594eb397fd99e75ab25744d1419fceece961bbfe0bcee9785123216"
FOLDER = "citylights"  # what "before" and "after" are both called in the address
PAGES = ("home", "news", "tickets", "survey")


def _check(data: bytes) -> bytes:
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise SystemExit("W3C's archive differs from the one this test was written for; not using it.")
    return data


def download() -> None:
    if ARCHIVE.exists():
        _check(ARCHIVE.read_bytes())
        print(f"Already there: {ARCHIVE}")
        return
    with urllib.request.urlopen(URL, timeout=60) as r:
        data = _check(r.read())
    ARCHIVE.parent.mkdir(exist_ok=True)
    ARCHIVE.write_bytes(data)
    print(f"Saved {ARCHIVE}")


@lru_cache(maxsize=1)
def _files() -> dict[str, bytes]:
    if not ARCHIVE.exists():
        raise SystemExit("W3C's demo site is not downloaded yet. Run: python -m personatest.w3c_site")
    with zipfile.ZipFile(io.BytesIO(_check(ARCHIVE.read_bytes()))) as z:
        return {n: z.read(n) for n in z.namelist() if not n.endswith("/")}


def _replace(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise ValueError(f"Expected exactly one {old[:60]!r} in W3C's page, found {text.count(old)}")
    return text.replace(old, new)


def page(version: str, name: str) -> str:
    """One page of the demo without W3C's frame around it."""
    text = _files()[f"{version}/{name}.html"].decode("utf-8").replace("\r\n", "\n")
    text, titles = re.subn(r"\s*\[\w+ \w+ Page\](?=</title>)", "", text, flags=re.I)
    start, body = text.index('<div id="meta-header">'), text.index('<div id="page">')
    end, close = text.index('<div id="meta-footer"'), re.search(r"</body>", text, re.I).start()
    text = text[:start] + text[body:end] + text[close:]
    text = _replace(text, '<p class="skip" id="startcontent">Demo starts here</p>', "")
    assert titles == 1
    return re.sub(r'href="https?://[^"]*"', 'href="../offsite.html"', text)


def survey_errors(form: dict[str, str]) -> set[str]:
    """The checks of W3C's survey.php. The newsletter part is optional, but must be complete once it is started."""
    errors = set()
    if "res" not in form:
        errors.add("park")
    if form.get("cc", "0") == "0":
        errors.add("city")
    name, mail, again = (form.get(k, "") for k in ("n", "em", "ev"))
    if name or mail or again:
        if not name:
            errors.add("name")
        if "t" not in form:
            errors.add("title")
        if len(mail) < 6 or not re.search(r"^[a-zA-Z0-9_.-]+@[a-zA-Z0-9-]+.[a-zA-Z0-9-.]+$", mail):
            errors.add("mail")
        if len(again) < 6 or mail != again:
            errors.add("match")
    return errors


def answer_survey(version: str, form: dict[str, str], errors: set[str]) -> str:
    """The page survey.php sends back: the form again if there are errors, otherwise the result."""
    text = page(version, "survey")
    start, end = text.index('<form action="survey.php"'), text.index("</form>", text.index('<form action="survey.php"')) + len("</form>")
    form_html = text[start:end]

    if version == "before":  # says what is missing in red only, and forgets everything that was filled in
        if not errors:
            return text[:start] + "<p>&nbsp;</p>" + text[end:]
        red = '<font color="red">{}</font>'
        for key, question in (("park", "Which is your favorite city park?"), ("city", "Which city do you find is the greenest?")):
            if key in errors:
                form_html = _replace(form_html, question, red.format(question))
        for key, message in (("name", "No name provided for the newsletter."), ("title", "No title provided for your name."),
                             ("mail", "Incorrect eMail address provided."), ("match", "eMail address does not match verification.")):
            if key in errors:  # only the first one is shown
                after = form_html.index("</tr>", form_html.index("Do you want to receive a free newsletter?")) + len("</tr>")
                form_html = form_html[:after] + f"<tr><td>{red.format(message)}</td></tr>" + form_html[after:]
                break
        return text[:start] + form_html + text[end:]

    result = "Submission Failed" if errors else "Submission Completed"
    text = text.replace("Citylights Survey</title>", f"Citylights Survey - {result}</title>")
    text = text.replace("<h1>Citylights Survey</h1>", f"<h1>Citylights Survey - {result}</h1>")
    start, end = text.index('<form action="survey.php"'), text.index("</form>", text.index('<form action="survey.php"')) + len("</form>")
    if not errors:
        return text[:start] + ('<p id="submissionsuccess">Thank you for submitting your vote, it has been successfully recorded.</p>'
                               "<p><strong>Note:</strong> this submission is part of the Demo; none of this data is stored and "
                               "there is no newsletter subscription.</p>") + text[end:]

    star = '<strong><abbr title="Required">*</abbr>'
    items = [m for k, m in (
        ("park", "<li>You have not selected a <a href='#park'>favorite park</a></li>"),
        ("city", "<li><label for='cc'>You have not selected a <a href='#city'>greenest city</a></label></li>"),
        ("name", "<li><label for='name'>You have not provided a <a href='#namenewsletter'>name for the optional newsletter</a></label></li>"),
        ("title", "<li><label for='t'>You have not selected a <a href='#namenewsletter'>title for the optional newsletter</a></label></li>"),
        ("mail", "<li><label for='em'>You have not provided a <a href='#emailinput'>valid eMail for the optional newsletter</a></label></li>"),
        ("match", "<li><label for='ev'>You have not provided a <a href='#emailvalid'>matching eMail-retype for the optional newsletter</a></label></li>"),
    ) if k in errors]
    many = len(items) > 1
    summary = (f'<div id="submissionerrors"><p><strong>Error</strong> - the submission failed due to the following {len(items)} '
               f'problem{"s" if many else ""}:</p><ol>{"".join(items)}</ol><p>The respective field{"s have" if many else " has"} been '
               'marked with an asterisk (<abbr title="Required">*</abbr>) in the form below.</p></div>')
    form_html = _replace(form_html, '<form action="survey.php" method="post">', '<form action="survey.php" method="post">' + summary)
    for key, question in (("park", "Which is your favorite city park?"), ("city", "Which city do you find is the greenest?")):
        if key in errors:
            form_html = _replace(form_html, f"<p>{question}</p>", f'<p class="highlight">{star}</strong> {question} <br />'
                                                                  "<strong>Select one of the following:</strong></p>")
    if errors & {"name", "title"}:
        hint = (f"{star} Type your name" + (" and select your title" if "title" in errors else "") if "name" in errors
                else f"{star} Select your title") + "</strong><br> "
        form_html = _replace(form_html, '<p id="namenewsletter" class="input">', f'<p id="namenewsletter" class="input highlight">{hint}')
    if "mail" in errors:
        form_html = _replace(form_html, 'id="emailinput" class="input"', 'id="emailinput" class="input highlight"')
        form_html = _replace(form_html, "eMail Address:", f"{star} Invalid eMail Address:</strong>")
    if "match" in errors:
        form_html = _replace(form_html, 'id="emailvalid" class="input"', 'id="emailvalid" class="input highlight"')
        form_html = _replace(form_html, "Retype eMail:", f"{star} Retype eMail:</strong>")
    # What was filled in is kept.
    for field in ("res", "t"):
        if field in form:
            form_html = re.sub(rf'(<input type="radio" name="{field}" [^>]*value="{re.escape(html.escape(form[field]))}"[^>]*)>',
                               r'\1 checked="yes">', form_html)
    if form.get("cc", "0") != "0":
        form_html = form_html.replace(f'<option value="{html.escape(form["cc"])}">', f'<option value="{html.escape(form["cc"])}" selected="yes">')
    for field in ("n", "em", "ev"):
        if form.get(field):
            value = html.escape(form[field])
            form_html = re.sub(rf'(<input type="text" name="{field}" [^>]*)>', lambda m: f'{m[1]} value="{value}">', form_html)
    return text[:start] + form_html + text[end:]


def serve(port: int, version: str) -> str:
    """Starts the local site and returns the address of its home page."""
    files = _files()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, body: bytes, kind: str = "text/html; charset=utf-8", status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _go(self, address: str) -> None:
            self.send_response(303)
            self.send_header("Location", address)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            parts = urlsplit(self.path)
            path = parts.path.lstrip("/")
            name = path.removeprefix(f"{FOLDER}/")
            if path in ("", "Overview.html", f"{FOLDER}/"):
                return self._go(f"/{FOLDER}/home.html")
            if path == f"{FOLDER}/survey.php":
                if parts.query.startswith("sent"):
                    return self._send(answer_survey(version, {}, set()).encode())
                return self._go(f"/{FOLDER}/survey.html")
            if path.startswith(f"{FOLDER}/"):
                if name.removesuffix(".html") in PAGES:
                    return self._send(page(version, name.removesuffix(".html")).encode())
                path = f"{version}/{name}"
            if path == "img/chart1.png":
                path = f"{version}/img/chart1.png"
            # W3C's reports, annotated copies and the other version are not reachable: only pictures, styles and scripts.
            if path != "offsite.html" and not re.search(r"\.(gif|jpe?g|png|css|js)$", path, re.I) or path not in files:
                return self._send(b"<h1>Page not found</h1>", status=404)
            kind = mimetypes.guess_type(path)[0] or "application/octet-stream"
            self._send(files[path], kind + ("; charset=utf-8" if kind.startswith("text/") else ""))

        def do_POST(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8", "replace")
            if urlsplit(self.path).path != f"/{FOLDER}/survey.php":
                return self._go("/offsite.html")  # the repaired version's topic menu is a form
            form = {k: v[-1] for k, v in parse_qs(raw, keep_blank_values=True).items()}
            errors = survey_errors(form)
            if errors:
                return self._send(answer_survey(version, form, errors).encode())
            self._go(f"/{FOLDER}/survey.php?sent=1")

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{port}/{FOLDER}/home.html"


if __name__ == "__main__":
    download()
