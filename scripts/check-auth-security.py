"""Exercise only a disposable site and a loopback BSD syslog listener."""
import base64
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import time
import urllib.parse
from contextlib import closing


SITE = Path(__file__).resolve().parents[1] / "site"


def check(root, udp):
    for d in ("src", "views"):
        shutil.copytree(SITE / d, root / d)
    for entry in SITE.glob("*.php"):
        shutil.copy2(entry, root / entry.name)
    (root / "books").mkdir()
    (root / "sessions").mkdir()
    (root / "config.env").write_text(
        'AUTH_ENABLED=1\nAUTH_USERNAME=tester\nAUTH_PASSWORD=Fixture-only-123\n'
        'AUTH_SECRET_KEY=local-fixture\nCALIBRE_LIBRARY_PATH=books\n'
        'SITE_BASE_URL="https://library.test:9443/catalog"\n', encoding="utf-8")
    # Set a known challenge in this fixture only. Never read a real captcha or session.
    (root / "router.php").write_text("""<?php
if ($_SERVER['SCRIPT_NAME'] === '/login.php' && $_SERVER['REQUEST_METHOD'] === 'POST') {
    session_start();
    $_SESSION['auth_login_captcha'] = ['code'=>'DEMO1', 'issued_at'=>time()];
}
return false;
""", encoding="utf-8")
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "SYSTEMROOT", "WINDIR", "TEMP", "TMP") if k in os.environ}
    env.update(LOGIN_SYSLOG_HOST="127.0.0.1", LOGIN_SYSLOG_PORT=str(udp.getsockname()[1]))
    subprocess.run(["php", "init_runtime.php"], cwd=root, env=env, check=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(["php", "-d", "session.save_path=sessions", "-S", base[7:], "router.php"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=root, env=env)
    cookies = {}
    count = 0

    def request(path, body=None, expected=200, who="browser", **headers):
        nonlocal count
        if who in cookies:
            headers["Cookie"] = cookies[who]
        if body is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            body = urllib.parse.urlencode(body)
        with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=10)) as conn:
            conn.request("POST" if body is not None else "GET", "/" + path, body, headers)
            reply = conn.getresponse()
            content = reply.read().decode("utf-8")
            if reply.getheader("Set-Cookie"):
                for key, value in reply.getheaders():
                    if key.lower() == "set-cookie" and value.startswith("PHPSESSID="):
                        cookies[who] = value.split(";")[0]
            assert reply.status == expected, (path.split("?")[0], reply.status, expected, content[:100])
            count += 1
            return content

    def page(path, who="browser"):
        html = request(path, who=who)
        csrf = re.search(r'<meta name="csrf-token" content="([0-9a-f]{64})"', html).group(1)
        for form in re.findall(r'<form\b.*?</form>', html, re.S):
            if 'method="post"' in form:
                assert f'name="csrf_token" value="{csrf}"' in form
            else:
                assert 'name="csrf_token"' not in form
        return csrf

    def token(uid=1):
        with closing(sqlite3.connect(root / "data/auth_settings.sqlite")) as db:
            return db.execute("select api_token from users where id=?", (uid,)).fetchone()[0]

    def log(method, result="success"):
        payload = udp.recv(2048)
        assert len(payload) <= 1024 and b"\n" not in payload and b"\r" not in payload
        assert payload.startswith(b"<86>" if result == "success" else b"<84>")
        assert f" SamBooksLib: event=login method={method} result={result} ".encode() in payload
        assert b"ip=127.0.0.1" in payload
        assert all(value.encode() not in payload for value in secrets)

    try:
        for _ in range(100):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=.1):
                    break
            except OSError:
                time.sleep(.05)
        pre = page("login.php")
        other = page("login.php", "second")
        old = token()
        creds = dict(username="tester", password="Fixture-only-123", captcha="DEMO1")
        secrets = [old, pre, other, creds["password"], "Fixture-after-456"]
        request("login.php", creds, 403)
        request("login.php", dict(creds, csrf_token=other), 403)
        request("login.php", dict(creds, csrf_token=pre, captcha="wrong"))
        log("web_captcha", "failure")
        request("login.php", dict(creds, csrf_token=pre), 302, Origin=base)
        log("web")
        csrf = page("settings.php")
        assert csrf != pre and page("admin_settings.php") == csrf
        secrets.append(csrf)
        for endpoint in ("index", "admin_settings", "settings", "send", "logout", "theme", "read", "scan_request"):
            request(endpoint + ".php", {}, 403)
        for endpoint in ("logout", "send"):
            request(endpoint + ".php", expected=405)
        request("magic_login.php?action=create", {}, 403, who="second")
        request("magic_login.php", {"action": "authorize"}, 403)
        request("settings.php", dict(action="rotate_token", csrf_token=pre), 403)
        for origin in ("https://elsewhere.test", "https://library.test", "http://library.test:9443", "null"):
            request("settings.php", dict(action="rotate_token", csrf_token=csrf), 403, Origin=origin)
        assert old == token()
        request("admin_settings.php", dict(action="admin_create_user", username="fixture-user",
                                          password="Sample-users-445", csrf_token=csrf))
        initial = token(2)
        edit = dict(action="admin_update_user", target_user_id=2, target_username="fixture-user",
                    target_enabled="1", csrf_token=csrf)
        request("admin_settings.php", edit)
        assert initial == token(2)
        request("admin_settings.php", dict(edit, target_password="Replacement-123"))
        assert initial != token(2) and old == token()
        assert page("admin_settings.php") == csrf
        header = {"Accept": "application/json", "X-CSRF-Token": csrf, "Origin": "https://library.test:9443"}
        request("theme.php", {"theme": "dark"}, **header)
        request("scan_request.php", {"action": "rebuild"}, 202, **header)
        request("send.php", {}, 400, **header)
        request("read.php", {}, 400, **header)
        request("index.php", dict(action="save_sort", sort="author", direction="asc"), 204, **header)
        request("settings.php", dict(action="change_password", csrf_token=csrf, current_password=creds["password"],
                                     password="Fixture-after-456", confirm_password="different"))
        assert old == token()
        request("settings.php", dict(action="change_password", csrf_token=csrf, current_password=creds["password"],
                                     password="Fixture-after-456", confirm_password="Fixture-after-456"))
        new = token()
        assert new != old and len(new) == 48
        secrets.append(new)
        request("opds.php?token=" + old, expected=401, who="anonymous")
        log("opds_token", "failure")
        request("opds.php?opds_path=" + new, who="reader")
        log("opds_token")
        basic = base64.b64encode(b"tester:Fixture-after-456").decode()
        secrets.append(basic)
        request("opds.php", who="basic", Authorization="Basic " + basic)
        log("opds_basic")
        local_log = (root / "data/opds-auth.log").read_text()
        assert old not in local_log and new not in local_log and "uri=" not in local_log
        magic = json.loads(request("magic_login.php?action=create", {"csrf_token": other}, who="second"))["token"]
        secrets.append(magic)
        request("magic_login.php", dict(action="authorize", token=magic, csrf_token=csrf))
        status = request("magic_login.php?action=status&token=" + magic, who="second")
        assert json.loads(status)["status"] == "authenticated"
        log("magic")
        assert page("settings.php", "second") != other
        request("logout.php", {"csrf_token": csrf}, 302)
        request("settings.php", expected=302)
        (root / "config.env").write_text("AUTH_ENABLED=0\nCALIBRE_LIBRARY_PATH=books\n")
        guest = page("admin_settings.php", "guest")
        request("admin_settings.php", dict(action="admin_clear_opds_cache"), 403, who="guest")
        request("admin_settings.php", dict(action="admin_clear_opds_cache", csrf_token=guest), who="guest")
        print(f"PASS: {count} HTTP checks, token rotation, CSRF, QR login and BSD syslog")
    finally:
        proc.terminate()
        proc.wait(timeout=5)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="bookslib-auth-") as tmp, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.bind(("127.0.0.1", 0))
        udp.settimeout(2)
        check(Path(tmp), udp)
