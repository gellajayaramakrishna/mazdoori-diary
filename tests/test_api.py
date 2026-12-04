"""End-to-end over HTTP: worker speaks (as text), saves, shares; contractor answers via link."""
import uuid

from app.timeutil import today_ist


def new_worker(client, name="Ramesh"):
    r = client.post("/api/workers", json={"name": name})
    assert r.status_code == 200
    return {"X-Worker-Token": r.json()["token"]}


def say(client, H, text, state=None):
    r = client.post("/api/turn", json={"text": text, "state": state}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def log_work(client, H, sentence="Aaj Sharma ji ki site pe 8 ghante kaam kiya, 500 tay hua, 200 advance mila"):
    r1 = say(client, H, sentence)
    assert r1["action"] == "confirm", r1
    r2 = say(client, H, "haan", r1["state"])
    assert r2["action"] == "save"
    r = client.post("/api/entries", headers=H, json={
        "client_id": uuid.uuid4().hex, "intent": r2["intent"], "draft": r2["draft"], "transcripts": r2["transcripts"],
        "lat": 18.52, "lon": 73.85, "accuracy": 12})
    assert r.status_code == 200, r.text
    return r.json()


def test_worker_api_needs_token(client):
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/me", headers={"X-Worker-Token": "nope"}).status_code == 401


def test_full_flow_with_contractor_changing_his_answer(client):
    H = new_worker(client)
    saved = log_work(client, H)
    assert saved["needs_phone"] and saved["say"] == "Sharma ji ka number boliye."
    cid = saved["contractor"]["id"]

    bad = client.post(f"/api/contractors/{cid}/phone", headers=H, json={"phone": "12345"})
    assert bad.status_code == 400 and bad.json()["code"] == "bad_phone"
    ph = client.post(f"/api/contractors/{cid}/phone", headers=H, json={"phone": "nau aath saat chhe paanch chaar teen do ek zero"})
    assert ph.status_code == 200
    share = ph.json()["share"]
    assert share["wa"].startswith("https://wa.me/919876543210?text=")
    assert "/c/" in share["text"] and "/payroll/" in share["text"]
    client.post("/api/shared", headers=H, json={"entry_ids": [share["entry_id"]]})

    token = share["text"].split("/c/")[1].split()[0]
    view = client.get(f"/api/c/{token}").json()
    assert view["worker_name"] == "Ramesh" and view["entry"]["wage"] == 500 and "token" not in view["entry"]

    # contractor taps "Galat" by mistake ... then changes his mind
    r = client.post(f"/api/c/{token}/respond", json={"response": "dispute", "proposed": {"wage": 450}, "note": "450 tha"})
    assert r.status_code == 200
    det = client.get(f"/api/contractors/{cid}", headers=H).json()
    assert det["entries"][0]["status"] == "disputed"
    client.post(f"/api/c/{token}/respond", json={"response": "confirm"})
    det = client.get(f"/api/contractors/{cid}", headers=H).json()
    e = det["entries"][0]
    assert e["status"] == "confirmed" and [x["response"] for x in e["responses"]] == ["dispute", "confirm"]
    assert det["summary"]["balance_paise"] == 30000


def test_worker_correction_sends_new_link_and_old_link_redirects(client):
    H = new_worker(client)
    saved = log_work(client, H)
    cid = saved["contractor"]["id"]
    client.post(f"/api/contractors/{cid}/phone", headers=H, json={"phone": "9876543210"})
    eid = saved["entry"]["id"]
    old_token = client.get(f"/api/entries/{eid}/share", headers=H).json()["text"].split("/c/")[1].split()[0]
    r = client.post(f"/api/entries/{eid}/correct", headers=H, json={"client_id": uuid.uuid4().hex,
                    "draft": {"date": today_ist().isoformat(), "hours": 9, "wage": 550, "advance": 200}})
    assert r.status_code == 200 and "सुधार" in r.json()["share"]["text"]
    old = client.get(f"/api/c/{old_token}").json()
    assert old["new_token"]
    resp = client.post(f"/api/c/{old_token}/respond", json={"response": "confirm"})
    assert resp.status_code == 409 and resp.json()["new_token"] == old["new_token"]
    new_view = client.get(f"/api/c/{old['new_token']}").json()
    assert new_view["original"]["wage"] == 500 and new_view["entry"]["wage"] == 550


def test_accept_contractor_version(client):
    H = new_worker(client)
    saved = log_work(client, H)
    cid = saved["contractor"]["id"]
    client.post(f"/api/contractors/{cid}/phone", headers=H, json={"phone": "9876543210"})
    token = client.get(f"/api/entries/{saved['entry']['id']}/share", headers=H).json()["text"].split("/c/")[1].split()[0]
    client.post(f"/api/c/{token}/respond", json={"response": "dispute", "proposed": {"wage": 450, "advance": 200, "hours": 8}})
    r = client.post(f"/api/entries/{saved['entry']['id']}/accept", headers=H, json={"client_id": uuid.uuid4().hex})
    assert r.status_code == 200 and r.json()["entry"]["status"] == "confirmed"
    s = client.get(f"/api/contractors/{cid}", headers=H).json()["summary"]
    assert s["balance_paise"] == 25000


def test_contractor_says_worker_never_came(client):
    H = new_worker(client)
    saved = log_work(client, H)  # 500 tay, 200 advance
    cid = saved["contractor"]["id"]
    client.post(f"/api/contractors/{cid}/phone", headers=H, json={"phone": "9876543210"})
    token = client.get(f"/api/entries/{saved['entry']['id']}/share", headers=H).json()["text"].split("/c/")[1].split()[0]
    client.post(f"/api/c/{token}/respond", json={"response": "dispute", "proposed": {"wage": 0, "advance": 200}})
    client.post(f"/api/entries/{saved['entry']['id']}/accept", headers=H, json={"client_id": uuid.uuid4().hex})
    s = client.get(f"/api/contractors/{cid}", headers=H).json()["summary"]
    # no wage, but the 200 he handed over is still money received
    assert (s["wages_paise"], s["payments_paise"], s["balance_paise"]) == (0, 20000, -20000)


def test_offline_resend_is_not_duplicated(client):
    H = new_worker(client)
    body = {"client_id": "offline-1234567", "intent": "log_work",
            "draft": {"contractor": "Sharma", "day_part": "full", "wage": 600}}
    a = client.post("/api/entries", headers=H, json=body).json()
    b = client.post("/api/entries", headers=H, json=body).json()
    assert a["entry"]["id"] == b["entry"]["id"] and b["created"] is False


def test_server_rejects_tampered_entries(client):
    H = new_worker(client)
    base = {"intent": "log_work", "draft": {"contractor": "Sharma", "day_part": "full", "wage": 600}}
    for bad in [{"date": "2099-01-01"}, {"wage": -1}, {"wage": 99999999}, {"hours": 40, "day_part": None}, {"contractor": ""}]:
        body = {**base, "client_id": uuid.uuid4().hex, "draft": {**base["draft"], **bad}}
        r = client.post("/api/entries", headers=H, json=body)
        assert r.status_code == 400, bad


def test_workers_cannot_see_each_other(client):
    H1 = new_worker(client, "Ramesh")
    saved = log_work(client, H1)
    H2 = new_worker(client, "Suresh")
    assert client.get(f"/api/contractors/{saved['contractor']['id']}", headers=H2).status_code == 404
    assert client.post(f"/api/entries/{saved['entry']['id']}/cancel", headers=H2,
                       json={"client_id": uuid.uuid4().hex}).status_code == 404


def test_voice_questions(client):
    H = new_worker(client)
    log_work(client, H)
    r = say(client, H, "Sharma ji ka kitna baaki hai?")
    assert r["action"] == "query" and r["say"].startswith("Sharma ji ka 300 baaki hai.")
    r = say(client, H, "Kaun kaun paisa dena baaki hai?")
    assert "Kul 300 baaki" in r["say"]
    r = say(client, H, "Hisaab bhejo")
    assert r["action"] == "hisaab" and len(r["targets"]) == 1
    proof = client.get(f"/api/proof/{r['targets'][0]['proof_token']}").json()
    assert proof["chain_ok"] and proof["summary"]["balance_paise"] == 30000


def test_transcribe_guards(client):
    H = new_worker(client)
    short = client.post("/api/transcribe", headers=H, data={"duration_ms": "300", "voiced_ratio": "0.9"},
                        files={"audio": ("a.webm", b"x" * 5000, "audio/webm")}).json()
    assert short["unclear"] and short["say"].startswith("Awaaz saaf nahi aayi")
    silent = client.post("/api/transcribe", headers=H, data={"duration_ms": "3000", "voiced_ratio": "0.01"},
                         files={"audio": ("a.webm", b"x" * 5000, "audio/webm")}).json()
    assert silent["unclear"]
    # no key configured in tests -> 503 so the phone falls back to typing / browser speech
    off = client.post("/api/transcribe", headers=H, data={"duration_ms": "3000", "voiced_ratio": "0.8"},
                      files={"audio": ("a.webm", b"x" * 5000, "audio/webm")})
    assert off.status_code == 503


def test_bad_links_and_security_headers(client):
    assert client.get("/api/c/short").status_code == 404
    assert client.get("/api/c/" + "A" * 30).status_code == 404
    assert client.get("/api/payroll/" + "A" * 30).status_code == 404
    r = client.get("/")
    assert r.status_code == 200 and "Mazdoori Diary" in r.text
    assert r.headers["referrer-policy"] == "no-referrer" and "frame-ancestors 'none'" in r.headers["content-security-policy"]
    for page in ["/c/abcdefghijk", "/payroll/abcdefghijk", "/p/abcdefghijk", "/sw.js", "/manifest.webmanifest"]:
        assert client.get(page).status_code == 200


def test_contractor_response_rate_limited(client):
    H = new_worker(client)
    saved = log_work(client, H)
    client.post(f"/api/contractors/{saved['contractor']['id']}/phone", headers=H, json={"phone": "9876543210"})
    token = client.get(f"/api/entries/{saved['entry']['id']}/share", headers=H).json()["text"].split("/c/")[1].split()[0]
    codes = [client.post(f"/api/c/{token}/respond", json={"response": "confirm"}).status_code for _ in range(31)]
    assert codes.count(429) >= 1  # 20 answers per entry, 30 per 10 min per network


def test_payroll_page_data(client):
    H = new_worker(client)
    saved = log_work(client, H)
    ph = client.post(f"/api/contractors/{saved['contractor']['id']}/phone", headers=H, json={"phone": "9876543210"}).json()
    ptoken = ph["contractor"]["payroll_token"]
    d = client.get(f"/api/payroll/{ptoken}").json()
    assert d["workers"][0]["worker"]["name"] == "Ramesh" and d["total_due_paise"] == 30000
    r = client.post(f"/api/payroll/{ptoken}/confirm", json={"contractor_id": saved["contractor"]["id"]}).json()
    assert r["confirmed"] == 1


def test_price_tag_hundreds_from_speech_are_read_as_hundreds():
    from app.llm import clean_transcript as c
    assert c("Sharma site full day 5.00 agreed") == "Sharma site full day 500 agreed"
    assert c("pura din, 8.00 rupaye tay, 2.00 advance.") == "pura din, 800 rupaye tay, 200 advance."
    assert c("5:00 tay") == "500 tay" and c("5 00 tay") == "500 tay" and c("₹8.00.") == "₹800."
    # real decimals, times and hours are left alone
    for keep in ("512.50 tay", "500.00 tay", "1.00 lakh", "2.00 hazaar", "8.00 ghante", "8:00 baje", "9.00 am",
                 "8 hours", "phone 98123 45678"):
        assert c(keep) == keep


def test_retired_model_falls_back_and_is_remembered(monkeypatch):
    import json as _json
    from app import llm
    from app.config import settings

    calls = []

    class Resp:
        def __init__(self, status, body):
            self.status_code, self._body = status, body
            self.text = body if isinstance(body, str) else _json.dumps(body)

        def json(self):
            return self._body

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, headers=None, json=None):
            calls.append(json["model"])
            if json["model"] == "llama-3.3-70b-versatile":
                return Resp(400, '{"error":{"message":"The model `llama-3.3-70b-versatile` has been decommissioned",'
                                 '"code":"model_decommissioned"}}')
            assert json.get("reasoning_effort") == "low"
            return Resp(200, {"choices": [{"message": {"content": '```json\n{"intent": "log_work", "wage": 500}\n```'}}]})

    monkeypatch.setattr(llm.httpx, "Client", FakeClient)
    monkeypatch.setattr(llm, "_working_model", None)
    from dataclasses import replace
    monkeypatch.setattr(llm, "settings", replace(settings, llm_api_key="test-key", llm_model="llama-3.3-70b-versatile"))
    assert llm.settings.llm_enabled
    assert llm.extract("Sharma site 500", []) == {"intent": "log_work", "wage": 500}
    assert calls == ["llama-3.3-70b-versatile", "openai/gpt-oss-120b"]
    calls.clear()
    assert llm.extract("Sharma site 500", [])["wage"] == 500
    assert calls == ["openai/gpt-oss-120b"]  # the dead model is not tried again


def test_default_model_is_a_current_one():
    from app.config import settings
    assert "llama-3.3" not in settings.llm_model


def test_named_question_answers_one_contractor_even_if_the_model_says_everyone(client, monkeypatch):
    import dataclasses

    from app import llm
    from app import main as main_mod

    H = new_worker(client)
    log_work(client, H)
    log_work(client, H, "Aaj Verma ji ki site pe 8 ghante kaam kiya, 600 tay hua")
    # with the model on, it labels the question "who all owe me"
    monkeypatch.setattr(main_mod, "settings", dataclasses.replace(main_mod.settings, llm_api_key="test"))
    monkeypatch.setattr(llm, "extract", lambda *a, **k: {"intent": "query_all", "contractor": None})
    r = say(client, H, "Sharma ji ka kitna baaki hai?")
    assert r["action"] == "query" and r["say"].startswith("Sharma ji ka 300 baaki hai."), r["say"]
    assert "Verma" not in r["say"]
    r = say(client, H, "How much does Verma owe me?")
    assert "Verma" in r["say"] and "Sharma" not in r["say"], r["say"]


def test_speech_prompt_carries_the_workers_contractor_names():
    from app import llm
    p = llm.stt_prompt("hi", ["Sharma", "Verma", "sharma", "  Gupta  "])
    assert p.startswith(llm.STT_PROMPT) and p.endswith(" Sharma, Verma, Gupta.")
    assert llm.stt_prompt("en", []) == llm.STT_PROMPTS["en"]
    many = llm.stt_prompt("hi", [f"Name{i}" for i in range(40)])
    assert many[len(llm.STT_PROMPT):].count(",") == 11 and "Name11." in many  # capped at 12 names
    # the hint is a word list: no example question or other contractor's name that a short clip could copy
    for hint in llm.STT_PROMPTS.values():
        assert "?" not in hint and "Sharma" not in hint and "Verma" not in hint and "शर्मा" not in hint


def test_prompt_echo_is_removed_and_real_speech_kept():
    from app import llm
    p = llm.stt_prompt("hi", ["Sharma", "Verma", "Gupta"])
    assert llm.clean_transcript(llm.strip_prompt_echo(p, p)) == ""
    assert llm.strip_prompt_echo(llm.STT_PROMPT + " Gupta ji ka kitna baaki hai?", p) == "Gupta ji ka kitna baaki hai?"
    assert llm.strip_prompt_echo("Sharma, Verma, Gupta. Gupta ji ka kitna baaki hai?", p) == "Gupta ji ka kitna baaki hai?"
    for said in ("Gupta ji ka kitna baaki hai?", "Aaj Sharma ji ki site pe pura din, 500 tay", "Sharma ji ne 500 diye"):
        assert llm.strip_prompt_echo(said, p).rstrip("?") == said.rstrip("?")


def test_transcribe_sends_language_and_hint(monkeypatch):
    import dataclasses

    from app import llm
    sent = {}

    class Resp:
        status_code = 200

        def json(self):
            return {"text": llm.STT_PROMPT + " Gupta ji ka kitna baaki hai?"}

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, headers=None, files=None, data=None):
            sent.update(data)
            return Resp()

    monkeypatch.setattr(llm, "settings", dataclasses.replace(llm.settings, stt_api_key="test"))
    monkeypatch.setattr(llm.httpx, "Client", FakeClient)
    assert llm.transcribe(b"x" * 100, "a.webm", "audio/webm", "hi", ["Gupta"]) == "Gupta ji ka kitna baaki hai?"
    assert sent["language"] == "hi" and sent["prompt"].endswith(" Gupta.")
    llm.transcribe(b"x" * 100, "a.webm", "audio/webm", "te", [])
    assert sent["language"] == "te"


def test_transcribe_sends_own_contractors_as_hints(client, monkeypatch):
    import dataclasses

    from app import llm
    from app import main as main_mod

    H = new_worker(client)
    log_work(client, H)
    seen = {}

    def fake(audio, filename, content_type, lang="hi", names=None):
        seen["names"], seen["lang"] = names, lang
        return "Sharma ji ka kitna baaki hai?"

    monkeypatch.setattr(main_mod, "settings", dataclasses.replace(main_mod.settings, stt_api_key="test"))
    monkeypatch.setattr(llm, "transcribe", fake)
    r = client.post("/api/transcribe", headers=H, data={"duration_ms": "2500", "voiced_ratio": "0.8", "lang": "hi"},
                    files={"audio": ("a.webm", b"x" * 4000, "audio/webm")})
    assert r.status_code == 200 and r.json()["text"] == "Sharma ji ka kitna baaki hai?"
    assert seen == {"names": ["Sharma"], "lang": "hi"}
