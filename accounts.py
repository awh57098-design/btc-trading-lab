"""Desk logins and independent trading rounds."""
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from secrets import token_hex
from time import time
from flask import abort, request, redirect, render_template
from werkzeug.security import check_password_hash, generate_password_hash
import desk_engine as e
from paper_trade import COOKIE as OLD_COOKIE, valid_account, make_order_token, read_order_token

COOKIE = "desk_guest"
SESSION = "__Host-trading"
TTL = 7 * 86400

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

def identity(db):
    sid = request.cookies.get(SESSION, "") if request.is_secure else ""
    user = db.execute("""SELECT u.root,u.name FROM login_sessions s JOIN traders u ON u.root=s.root
                         WHERE s.hash=? AND s.expires>?""", (digest(sid),int(time()))).fetchone() if sid else None
    if user:
        root, name = user
    else:
        root, name = request.cookies.get(COOKIE,request.cookies.get(OLD_COOKIE,"")), ""
        if not valid_account(root) or db.execute("SELECT 1 FROM traders WHERE root=?", (root,)).fetchone():
            return "", "", "", ""
    row = db.execute("SELECT current_id FROM trading_rounds WHERE root=?", (root,)).fetchone()
    owner = row[0] if row else root
    key = digest(sid+owner) if name else owner
    return root, name, owner, key

def current():
    with closing(sqlite3.connect(e.DB)) as db:
        return identity(db)

def context(owner):
    with closing(sqlite3.connect(e.DB)) as db:
        root,name,active,key = identity(db)
        if not active:
            root,key = owner,owner
        elif active!=owner:
            abort(409)
        history = db.execute("""SELECT ended,capital,trades FROM round_history WHERE root=?
                               ORDER BY rowid DESC LIMIT 10""",(root,)).fetchall()
        prefs = {k:json.loads(v) for k,v in db.execute("SELECT name,value FROM preferences WHERE root=?",(root,))} if name else {}
    return dict(username=name, rounds=history, prefs=prefs, nonce=make_order_token(key),
                view_id=digest("view:"+key)[:24])

def verify(db):
    root,name,owner,key=identity(db)
    nonce=read_order_token(key,request.form.get("token","")) if key else None
    if nonce is None or request.headers.get("Sec-Fetch-Site")=="cross-site":
        abort(403, "계좌가 변경됐거나 세션이 만료됐어요. 거래소를 새로고침해 주세요.")
    return root,name,owner,nonce

def restart(db, root, owner):
    if request.form.get("confirm")!="yes":
        raise e.DeskError("새 회차 시작 안내를 확인해 주세요.")
    amount=e.parse_decimal(request.form.get("amount",""),0,1_000_000_000)
    if amount<1000:
        raise e.DeskError("시작 금액은 1,000원부터 10억 원까지예요.")
    now=e.now_ms()
    db.execute("""INSERT INTO round_history(root,owner,ended,capital,trades)
        SELECT ?,?,?,carried_capital+(SELECT COALESCE(SUM(delta),0) FROM desk_funding WHERE owner=? AND mode='shared'),
        (SELECT COUNT(*) FROM desk_orders WHERE owner=? AND status='filled') FROM desk_unified WHERE owner=?""",
        (root,owner,now,owner,owner,owner))
    db.execute("UPDATE desk_orders SET status='cancelled',done=?,reason='회차 종료' WHERE owner=? AND status='pending'",(now,owner))
    db.execute("UPDATE desk_rules SET enabled=0,status='회차 종료' WHERE owner=?",(owner,))
    db.execute("DELETE FROM plans WHERE owner=?",(owner,))
    db.execute("UPDATE desk_positions SET status='archived',closed=? WHERE owner=? AND status='open'",(now,owner))
    fresh=token_hex(32)
    db.execute("INSERT OR REPLACE INTO trading_rounds VALUES (?,?)",(root,fresh))
    db.execute("INSERT INTO desk_unified VALUES (?,?)",(fresh,amount))
    e.update_wallet(db,fresh,amount)

def authentication():
    if not request.is_secure:
        abort(403,"HTTPS 주소에서 로그인해 주세요.")
    root,name,owner,key=current()
    if not root:
        if request.method!="GET":
            abort(403)
        res=redirect("/desk/account",303)
        res.set_cookie(COOKIE,token_hex(32),max_age=30*86400,secure=True,httponly=True,samesite="Lax")
        return res
    def page(error="",status=200):
        return render_template("login.html",nonce=make_order_token(key),error=error,username=name),status
    if request.method=="GET":
        return page()
    action=request.form.get("action")
    now=int(time())
    with e.transaction(e.DB) as db:
        if verify(db)[:3]!=(root,name,owner):
            abort(409)
        if action=="logout" and name:
            db.execute("DELETE FROM login_sessions WHERE hash=?",(digest(request.cookies[SESSION]),))
            res=redirect("/desk",303)
            res.delete_cookie(SESSION,secure=True,httponly=True,samesite="Lax")
            return res
        if name or action not in ("signup","login"):
            abort(400)
        ip=digest(request.headers.get("X-Real-IP") or request.remote_addr or "local")
        db.execute("DELETE FROM login_limits WHERE stamp<?",(now-300,))
        if db.execute("SELECT COUNT(*) FROM login_limits WHERE ip=?",(ip,)).fetchone()[0]>=30:
            return page("시도가 많아요. 5분 후 다시 시도해 주세요.",429)
        db.execute("INSERT INTO login_limits VALUES (?,?)",(ip,now))
        db.execute("DELETE FROM login_sessions WHERE expires<=?",(now,))
    login=request.form.get("username","").strip().lower()
    password=request.form.get("password","")
    if not re.fullmatch("[a-z0-9가-힣_]{3,24}",login) or not 10<=len(password)<=128:
        return page("아이디는 한글·영문·숫자·밑줄 3~24자, 비밀번호는 10~128자로 입력하세요.",400)
    if action=="signup":
        if password!=request.form.get("repeat"):
            return page("비밀번호 확인이 일치하지 않아요.",400)
        hashed=generate_password_hash(password,method="scrypt:32768:8:3")
        target=root
    else:
        with closing(sqlite3.connect(e.DB)) as db:
            user=db.execute("SELECT root,secret FROM traders WHERE name=?",(login,)).fetchone()
        if not user or not check_password_hash(user[1],password):
            return page("아이디 또는 비밀번호를 확인하세요.",400)
        target=user[0]
    sid=token_hex(32)
    with e.transaction(e.DB) as db:
        if verify(db)[:3]!=(root,name,owner):
            abort(409)
        if action=="signup":
            if not db.execute("INSERT OR IGNORE INTO traders VALUES (?,?,?)",(root,login,hashed)).rowcount:
                return page("이미 사용 중인 아이디예요.",409)
        db.execute("INSERT INTO login_sessions VALUES (?,?,?)",(digest(sid),target,now+TTL))
    res=redirect("/desk",303)
    res.set_cookie(SESSION,sid,max_age=TTL,secure=True,httponly=True,samesite="Lax")
    if action=="signup":
        res.delete_cookie(COOKIE,secure=True,httponly=True,samesite="Lax")
    return res

def preference():
    if not request.is_secure:
        abort(403)
    key=request.form.get("key","")
    if key not in {"stars","plans-v1"}|{"duels-"+m[4:] for m in e.MARKETS}:
        abort(400)
    raw=request.form.get("value","")
    try:
        value=json.loads(raw)
    except ValueError:
        abort(400)
    if key=="stars":
        if not isinstance(value,str) or any(s and "KRW-"+s not in e.MARKETS for s in value.split(",")):
            abort(400)
    elif not isinstance(value,list) or len(value)>30:
        abort(400)
    elif key=="plans-v1":
        if not all(isinstance(p,dict) and isinstance(p.get("name"),str) and isinstance(p.get("config"),dict)
                   and all(isinstance(v,str) for v in p["config"].values()) for p in value):
            abort(400)
    elif not all(isinstance(v,str) for v in value):
        abort(400)
    with e.transaction(e.DB) as db:
        root,name,_,_=verify(db)
        if not name:
            abort(403)
        db.execute("INSERT OR REPLACE INTO preferences VALUES (?,?,?)",(root,key,raw))
    return {"ok":True}
