#!/usr/bin/env python3
"""Daily check that the App Review demo account can actually get into both apps.

Added 04/11/2026 after Google rejected Live Desk twice (23/10, 27/10) for a failed
reviewer sign-in: the account had never been confirmed and had no access row, and
nothing looked. Exit 0 = fit for review, 1 = fault (the workflow goes red and the
GitHub failure triage picks it up), 2 = could not check. It prints no secrets.

Env: SUPABASE_URL, SUPABASE_SERVICE_KEY. Optional SUPABASE_ANON_KEY plus
LIVEDESK_REVIEWER_PASSWORD (a repo secret only Lou sets) add a real password sign-in.
"""
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

EMAIL = "review@elevateandthrive.uk"
# Second App Review account (review notes, 07/11/2026): its Live Desk subscription has
# ended, so reviewers can see the plans and buy (Hub Monthly/Annual from 1.2.1). Apple
# rejected 1.2.1 on 09/12/2026 for a sign-in error; this account was never checked.
EXPIRED_EMAIL = "review-expired@elevateandthrive.uk"
MIN_ACCESS_DAYS = 14
HUB_VERIFY = "https://medsalesintelligencehub.co.uk/wp-json/msh-login/v1/verify"


def faults_for(user, access, member, now):
    """The reasons a reviewer could not get in. Empty list = fit for review."""
    if not user:
        return ["account does not exist"]
    out = []
    if not user.get("email_confirmed_at"):
        out.append("email not confirmed: password sign-in fails whatever the password")
    banned = parse(user.get("banned_until"))
    if banned and banned > now:
        out.append("account is banned")
    until = parse((access or {}).get("store_expires_at"))
    if not until:
        out.append("no Live Desk access: reviewer would land on the paywall")
    elif until < now + dt.timedelta(days=MIN_ACCESS_DAYS):
        out.append(f"Live Desk access ends {until.date()}, under {MIN_ACCESS_DAYS} days away")
    if (member or {}).get("status") != "approved":
        out.append("no approved Industry Nurses membership")
    return out


def expired_faults_for(user, access, now):
    """The reasons the expired-subscription reviewer account could not get in, or would
    not reach the plans screen. Empty list = fit for review."""
    if not user:
        return ["expired account does not exist"]
    out = []
    if not user.get("email_confirmed_at"):
        out.append("expired account email not confirmed: password sign-in fails")
    banned = parse(user.get("banned_until"))
    if banned and banned > now:
        out.append("expired account is banned")
    until = parse((access or {}).get("store_expires_at"))
    if until and until > now:
        out.append(f"expired account has Live Desk access to {until.date()}: reviewers will not see the plans")
    return out


def hub_login_reason(pw):
    """WordPress's own login page names why a login fails (wrong password, unconfirmed
    account, captcha...). Returns that text with the email removed; never the password."""
    import html, re, http.cookiejar
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    op.addheaders = [("User-Agent", "MSH-reviewer-check")]
    base = "https://medsalesintelligencehub.co.uk/wp-login.php"
    try:
        op.open(base, timeout=30).read()
        data = urllib.parse.urlencode({"log": EMAIL, "pwd": pw, "wp-submit": "Log In", "testcookie": "1"}).encode()
        r = op.open(base, data=data, timeout=30)
        page, final = r.read().decode("utf-8", "replace"), r.geturl()
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code}"
    except (urllib.error.URLError, TimeoutError) as e:
        return type(e).__name__
    if "wp-admin" in final or "wordpress_logged_in_" in str([c.name for c in jar]):
        return "logged in (wp-login.php accepts the password)"
    m = re.search(r'id="login_error"[^>]*>(.*?)</div>', page, re.S)
    text = re.sub(r"<[^>]+>", " ", html.unescape(m.group(1))) if m else "no error shown; final page " + final.split("?")[0]
    return " ".join(text.replace(EMAIL, "<email>").replace(pw, "<pw>").split())[:300]


def parse(value):
    if not value:
        return None
    return dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def call(url, headers, data=None):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers={**headers, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, None


def main():
    base = os.environ.get("SUPABASE_URL", "").rstrip("/")
    key = os.environ.get("SUPABASE_SERVICE_KEY", "")
    if not base or not key:
        print("NOT CHECKED: SUPABASE_URL or SUPABASE_SERVICE_KEY missing")
        return 2
    h = {"apikey": key, "Authorization": "Bearer " + key}
    try:
        code, page = call(f"{base}/auth/v1/admin/users?per_page=1000", h)
        if code != 200:
            print(f"NOT CHECKED: admin users returned {code}")
            return 2
        users = page.get("users", [])
        user = next((u for u in users if (u.get("email") or "").lower() == EMAIL), None)
        expired = next((u for u in users if (u.get("email") or "").lower() == EXPIRED_EMAIL), None)
        expired_access = None
        if expired:
            _, rows = call(f"{base}/rest/v1/livedesk_access?select=store_expires_at&user_id=eq.{urllib.parse.quote(expired['id'])}", h)
            expired_access = rows[0] if rows else None
        access = member = None
        if user:
            q = urllib.parse.quote(user["id"])
            _, rows = call(f"{base}/rest/v1/livedesk_access?select=store_expires_at&user_id=eq.{q}", h)
            access = rows[0] if rows else None
            _, rows = call(f"{base}/rest/v1/ain_members?select=status&id=eq.{q}", h)
            member = rows[0] if rows else None
    except (urllib.error.URLError, TimeoutError) as e:
        print(f"NOT CHECKED: {type(e).__name__}")
        return 2

    now = dt.datetime.now(dt.timezone.utc)
    faults = faults_for(user, access, member, now) + expired_faults_for(expired, expired_access, now)
    anon, pw = os.environ.get("SUPABASE_ANON_KEY", ""), os.environ.get("LIVEDESK_REVIEWER_PASSWORD", "")
    if pw and os.environ.get("GITHUB_ACTIONS") == "true":
        # The Hub answers "Sign-in blocked" to GitHub runner IPs, so this step cannot be trusted there.
        print("Hub website login (Hub tab): skipped on GitHub runners (Hub blocks runner IPs); check from a local machine")
    elif pw:
        # The Hub tab (1.2.0+) logs in to the Hub website with the same email and password.
        # Apple rejected 1.2.1 on 09/12/2026 at this login ("Check your details and try again.").
        code, res = call(HUB_VERIFY, {"User-Agent": "MSH-reviewer-check"},
                         {"email": EMAIL, "password": pw, "redirect_to": "https://medsalesintelligencehub.co.uk/"})
        if code == 200 and (res or {}).get("redirect"):
            print("Hub website login (Hub tab): ok")
        else:
            faults.append(f"Hub website login (Hub tab) failed: {(res or {}).get('code', code)}; "
                          "set the WordPress password of user appreview to the review notes password")
            print("Hub wp-login.php says:", hub_login_reason(pw))
    epw = os.environ.get("LIVEDESK_REVIEWER_EXPIRED_PASSWORD", "")
    if anon and epw:
        code, res = call(f"{base}/auth/v1/token?grant_type=password", {"apikey": anon}, {"email": EXPIRED_EMAIL, "password": epw})
        if code != 200:
            faults.append(f"expired account real password sign-in failed: {(res or {}).get('error_code', code)}")
        else:
            print("expired account real password sign-in: ok")
    else:
        print("expired account real password sign-in: not checked (secret not set)")
    if anon and pw:
        code, res = call(f"{base}/auth/v1/token?grant_type=password", {"apikey": anon}, {"email": EMAIL, "password": pw})
        if code != 200:
            faults.append(f"real password sign-in failed: {(res or {}).get('error_code', code)}")
        else:
            print("real password sign-in: ok")
    else:
        print("real password sign-in: not checked (secret not set)")

    for f in faults:
        print("FAULT:", f)
    if faults:
        return 1
    print("Reviewer account fit for review")
    return 0


if __name__ == "__main__":
    sys.exit(main())
