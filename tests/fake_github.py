"""A pretend GitHub on 127.0.0.1 for self_update_test.py. It gives the answers Orion's own update asks for, and the wrong ones a test sets.

only_here() changes this Python only, never anything of Orion's: its checks of addresses run as they are, and no test reaches the real GitHub.
Started as a program it plays Windows' curl.exe: fake_github.py <port> <what curl.exe would get>
"""
import hashlib, http.client, http.server, json, re, socket, sys, threading, time, urllib.parse, urllib.request

API, WEB, STORE = "api.github.com", "github.com", "release-assets.githubusercontent.com"


def only_here(port, leaks, off=()):
    """From now on in this Python every https connection ends at the pretend GitHub, whatever its address says. All others are refused, and noted.
    As long as something is in `off`, there's no network at all, or what goes wrong is the error in it."""
    real = socket.create_connection

    class Here(http.client.HTTPConnection):
        default_port = 443

        def __init__(self, host, port=None, **k):
            super().__init__(host, port, **{x: k[x] for x in ("timeout", "source_address", "blocksize") if x in k})

        def connect(self):
            if off:
                raise off[0] if isinstance(off[0], Exception) else socket.gaierror(11001, "getaddrinfo failed")
            self.sock = real(("127.0.0.1", port), self.timeout)

    def shut(address, *a, **k):
        leaks.append("%s:%s" % tuple(address[:2]))
        raise OSError("this test lets nothing out to %s" % address[0])
    http.client.HTTPSConnection, socket.create_connection, urllib.request.getproxies = Here, shut, dict


class GitHub:
    def __init__(self, repo):
        self.repo, self.releases, self.asked, self.sent = repo, [], [], 0
        self.normal()
        g = self

        class Answer(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                g.answer(self)

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Answer)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def normal(self):
        """Nothing goes wrong: no limit, all of the file, at once, from GitHub's own storage."""
        self.limit = self.down = False    # limit "all": the release page says no as well
        self.store = "https://" + STORE   # where a download is sent on to
        self.hops = 0                     # extra redirects on the way there
        self.length = None                # the Content-Length to claim instead of the real one; "" = none
        self.cut = None                   # the connection ends after so many bytes
        self.slow = 0                     # seconds between pieces of 16 KB
        self.html = None                  # this text instead of the API's answer

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def release(self, version, zip_bytes, notes="Notes.", name=None, **change):
        """This is the newest release now. change = what is different in the API's answer; asset={...} for its file."""
        name = name or "Orion-%s.zip" % version
        tag, n, when = "v" + version, 1000 + len(self.releases), "2027-01-02T02:28:04Z"
        api, web = "https://%s/repos/%s/releases" % (API, self.repo), "https://%s/%s" % (WEB, self.repo)
        who = {"login": "github-actions[bot]", "id": 41898282, "type": "Bot", "site_admin": False}
        asset = {"url": "%s/assets/%d" % (api, n), "id": n, "node_id": "RA_x", "name": name, "label": "", "uploader": who, "content_type": "application/zip",
                 "state": "uploaded", "size": len(zip_bytes), "digest": "sha256:" + hashlib.sha256(zip_bytes).hexdigest(), "download_count": 0,
                 "created_at": when, "updated_at": when, "browser_download_url": "%s/releases/download/%s/%s" % (web, tag, name)}
        asset.update(change.pop("asset", {}))
        r = {"url": "%s/%d" % (api, n), "assets_url": "%s/%d/assets" % (api, n), "html_url": "%s/releases/tag/%s" % (web, tag), "id": n, "author": who,
             "upload_url": "https://uploads.github.com/repos/%s/releases/%d/assets{?name,label}" % (self.repo, n), "node_id": "RE_x", "tag_name": tag,
             "target_commitish": "main", "name": "Orion " + version, "draft": False, "immutable": False, "prerelease": False, "created_at": when,
             "updated_at": when, "published_at": when, "assets": [asset],
             "tarball_url": "https://%s/repos/%s/tarball/%s" % (API, self.repo, tag),
             "zipball_url": "https://%s/repos/%s/zipball/%s" % (API, self.repo, tag), "body": notes}
        r.update(change)
        self.releases.append((r, zip_bytes))
        return r

    def answer(self, h):
        host, url = h.headers.get("Host", "").split(":")[0], urllib.parse.urlsplit(h.path)
        self.asked.append((host, h.path, dict(h.headers)))
        r, body = self.releases[-1] if self.releases else (None, b"")
        web, path = "/" + self.repo + "/releases/", url.path

        def send(code, b=b"", kind="text/html; charset=utf-8", **more):
            h.send_response(code)
            for k, v in dict({"Content-Type": kind, "Content-Length": str(len(b))}, **{k.replace("_", "-"): v for k, v in more.items()}).items():
                h.send_header(k, v)
            h.end_headers()
            h.wfile.write(b)

        if self.down or self.limit == "all" and host == WEB:
            return send(503 if self.down else 429, b"<html>Unicorn!</html>")
        if host == API and path == "/repos/%s/releases/latest" % self.repo:
            rate = {"x_ratelimit_limit": "60", "x_ratelimit_remaining": "0" if self.limit else "59", "x_ratelimit_reset": str(int(time.time()) + 1800)}
            if self.limit:
                return send(403, json.dumps({"message": "API rate limit exceeded for 192.0.2.1. (But here's the good news: Authenticated requests get a "
                            "higher rate limit. Check out the documentation for more details.)", "documentation_url":
                            "https://docs.github.com/rest/overview/resources-in-the-rest-api#rate-limiting"}).encode(), "application/json; charset=utf-8", **rate)
            if self.html is not None:
                return send(200, self.html.encode(), **rate)
            if not r:
                return send(404, b'{"message": "Not Found", "status": "404"}', "application/json; charset=utf-8", **rate)
            b = json.dumps(r).encode()
            tag = 'W/"%s"' % hashlib.sha256(b).hexdigest()
            if h.headers.get("If-None-Match") == tag:
                return send(304, ETag=tag, **rate)
            return send(200, b, "application/json; charset=utf-8", ETag=tag, **rate)
        if host == WEB and r and path == web + "latest":
            return send(302, Location=r["html_url"])
        if host == WEB and r and path == web + "tag/" + r["tag_name"]:
            return send(200, ("<html><title>%s</title></html>" % r["name"]).encode())
        if r and path.startswith(web + "download/") or path.startswith("/hop/"):
            left = int(path.split("/")[2]) if path.startswith("/hop/") else self.hops
            return send(302, Location="https://%s/hop/%d" % (WEB, left - 1) if left else
                        self.store + "/github-production-release-asset/1/2?sp=r&sig=x&rscd=attachment%3B+filename%3D" + r["assets"][0]["name"])
        if path.startswith("/github-production-release-asset/"):
            h.send_response(200)
            h.send_header("Content-Type", "application/octet-stream")
            if self.length != "":
                h.send_header("Content-Length", str(len(body) if self.length is None else self.length))
            h.end_headers()
            for i in range(0, len(body) if self.cut is None else self.cut, 1 << 14):
                piece = body[i:min(i + (1 << 14), len(body) if self.cut is None else self.cut)]
                try:
                    h.wfile.write(piece)
                except OSError:   # (it hung up, as it should when something is wrong)
                    break
                self.sent += len(piece)
                time.sleep(self.slow)
            h.close_connection = True
            return
        send(404, b"<html>Not Found</html>")


def curl(port, args):
    """What curl.exe does with these arguments, when the pretend GitHub is the whole internet. An http address asks for the host "http.<name>".
    An option it doesn't know ends it, above all -k, which would switch off the check of certificates. -> curl's exit code"""
    names = {"-o": "--output", "-D": "--dump-header", "-w": "--write-out", "-H": "--header", "-A": "--user-agent", "-m": "--max-time"}
    known = {"--output", "--dump-header", "--write-out", "--header", "--user-agent", "--max-time", "--max-redirs", "--max-filesize", "--proto", "--proto-redir",
             "--connect-timeout", "--speed-limit", "--speed-time", "--url"}
    flags = {"--silent": "s", "--show-error": "S", "--fail": "f", "--location": "L", "--disable": "q", "--include": "i", "--globoff": "g", "--no-progress-meter": "",
             "--suppress-connect-headers": "", "--tlsv1.2": ""}
    args, opt, on, heads, out, url, out_to = list(args), {}, "", [], sys.stdout.buffer, None, None

    def end(code, why):
        sys.stderr.write("curl: (%d) %s\n" % (code, why))
        return code
    while args:
        a = args.pop(0)
        if names.get(a, a) in known:
            opt.setdefault(names.get(a, a), []).append(args.pop(0))
        elif a in flags or re.fullmatch("-[sSfLqig]+", a):
            on += flags.get(a, a)
        elif a.startswith("-"):
            return end(2, "option %s: is unknown" % a)
        else:
            opt.setdefault("--url", []).append(a)
    url, hops, code, body, trouble = opt["--url"][0], 0, 0, b"", 0
    while True:
        u = urllib.parse.urlsplit(url)
        only = (opt.get("--proto-redir") or opt.get("--proto") if hops else opt.get("--proto")) or ["=http,https"]
        if u.scheme not in only[0].strip("=").split(","):
            return end(1, 'Protocol "%s" disabled' % u.scheme)
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
        sent = dict({"User-Agent": (opt.get("--user-agent") or ["curl/8.0.1"])[0], "Accept": "*/*"}, **dict(h.split(": ", 1) for h in opt.get("--header", ())))
        c.request("GET", u.path + ("?" + u.query if u.query else ""), headers=dict(sent, Host=("" if u.scheme == "https" else "http.") + u.netloc))
        r = c.getresponse()
        code, to = r.status, r.headers.get("Location")
        to = urllib.parse.urljoin(url, to) if to and 300 <= code < 400 else ""
        heads.append("HTTP/1.1 %d %s\r\n%s\r\n" % (code, r.reason, "".join("%s: %s\r\n" % x for x in r.headers.items())))
        if "f" in on and code >= 400:
            trouble = end(22, "The requested URL returned error: %d" % code)
        elif int(r.headers.get("Content-Length") or 0) > int((opt.get("--max-filesize") or [1 << 40])[0]):
            trouble = end(63, "Maximum file size exceeded")
        elif not (to and "L" in on):
            try:
                body = r.read()
            except http.client.IncompleteRead as e:
                body, trouble = e.partial, end(18, "end of response with %s bytes missing" % e.expected)
        c.close()
        if not to or "L" not in on or trouble:
            break
        url, hops = to, hops + 1
        if hops > int((opt.get("--max-redirs") or [50])[0]):
            trouble = end(47, "Maximum (%d) redirects followed" % (hops - 1))
            break
    head = "".join(heads).encode("latin-1")
    for where, b in ((opt.get("--dump-header"), head), (opt.get("--output") or ["-"], head + body if "i" in on else body)):
        if where and where[0] == "-":
            out.write(b)
        elif where and (b or not trouble):
            with open(where[0], "wb") as f:
                f.write(b)
    said = {"http_code": "%03d" % code, "response_code": "%03d" % code, "url_effective": url, "redirect_url": "" if "L" in on else to, "size_download": str(len(body)),
            "num_redirects": str(hops), "content_type": ""}
    out.write(re.sub(r"%\{(\w+)\}", lambda m: said[m[1]], (opt.get("--write-out") or [""])[0].replace("\\r", "\r").replace("\\n", "\n")).encode())
    out.flush()
    return trouble


if __name__ == "__main__":
    sys.exit(curl(int(sys.argv[1]), sys.argv[2:]))
