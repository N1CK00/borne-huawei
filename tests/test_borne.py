import json, re
from datetime import datetime, timezone
from unittest.mock import patch
import pytest, requests
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from custom_components.borne_huawei import api, plans as pl
from custom_components.borne_huawei.const import DOMAIN

PLANS = [
 {"isValid":True,"isRepeat":True,"repeatPeriod":127,"startTime":"07:00","stopTime":"21:00","chargeMode":1,"maxChargePower":11.0,"isNotify":False},
 {"isValid":True,"isRepeat":True,"repeatPeriod":127,"startTime":"21:01","stopTime":"06:59","chargeMode":0,"maxChargePower":11.0,"isNotify":False}]
PEM = rsa.generate_private_key(65537, 2048).public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()

class Cloud:
    def __init__(s):
        s.plans=json.loads(json.dumps(PLANS)); s.on=1; s.sig={20012:"24",20001:"11.0",20002:"0",20005:"1",20006:"1.4",20007:"1.4",538976529:"1"}
        s.alive=False; s.captcha=False; s.bad=False; s.mangle=0; s.logins=0; s.writes=[]; s.cmds=[]; s.wrong_pw=False; s.nohist=False; s.status="11"; s.live=False
    def __call__(s, method, url, **k):
        path=re.sub(r"https://[^/]+","",url); j=k.get("json"); r=requests.Response(); r.status_code=200; r.url=url
        def out(b): r._content=b if isinstance(b,bytes) else json.dumps(b).encode(); return r
        assert "huawei.com" in url
        if path=="/unisso/config": return out({"showVerifyCode":s.captcha})
        if path=="/unisso/verifycode": return out(b"\x89PNGimage")
        if path=="/unisso/preValidVerifycode":
            ok=k["data"]["verifycode"]=="AB12"; s.captcha = s.captcha and not ok; return out(b"success" if ok else b"fail")
        if path=="/unisso/pubkey": return out({"enableEncrypt":True,"pubKey":PEM,"version":"v1","timeStamp":1})
        if "validateUser" in path:
            s.logins+=1; assert j["password"]!="secret"
            if s.wrong_pw: return out({"errorCode":"401","errorMsg":"bad password"})
            if "multiRegionName" not in j: return out({"errorCode":"470","errorMsg":None,"respMultiRegionName":["-1","uni002"]})
            assert j["multiRegionName"]=="uni002"; return out({"errorCode":"470","errorMsg":None,"respMultiRegionName":["-5","/ok"]})
        if path=="/ok": s.alive=True; return out(b"")
        if path.endswith("keep-alive"):
            if not s.alive: r.status_code=401; return out(b"")
            return out({"code":0,"payload":"tok"})
        if not s.alive: r.status_code=401; return out(b"")
        if path.endswith("company/current"): return out({"data":{"moDn":"NE=1"}})
        if path.endswith("device-list"): return out({"data":[{"dn":"NE=2","name":"NS1","mocTypeName":"Borne"}]})
        if path.endswith("/tree"): return out({"childList":[{"elementId":"10"}]})
        if path.endswith("mo-details"): return out({"data":{"mo":{"dnId":20}}})
        if path.endswith("get-realtime-info"): return out({"10":[{"id":10004,"value":s.status},{"id":10013,"value":"2.1"},{"id":10035,"value":"4"},{"id":10036,"value":"3600"}],"20":[{"id":10007,"value":"SCharger-22KT-S0"},{"id":10008,"value":"2660"},{"id":10001,"value":"C231"}]})
        if path.endswith("get-config-info"):
            c=j["conditions"][0]; return out({str(c["dnId"]):[{"id":i,"value":s.sig[i],"ranges":[{"minValue":4.1,"maxValue":11}]} for i in c["signals"]]})
        if path.endswith("set-config-info"):
            for c in j["changeValues"]: s.sig[int(c["id"])]=c["value"]
            return out(b"")
        if path.endswith("list-charge-record"):
            if s.nohist: r.status_code=500; return out(b"")
            return out({"code":0,"data":{"total":124,"records":[{"totalPower":0,"totalTime":0,"startTime":"5","stopTime":"6","chargeMode":0},{"totalPower":3.998,"totalTime":106,"startTime":"1798024977","stopTime":"1798031356","chargeMode":1}]}})
        if path.endswith("query-plan"): return out({"switchOn":s.on,"plans":s.plans})
        if path.endswith("config-plan"):
            s.writes.append(j); s.on=j["switchOn"]
            s.plans=[{a:b for a,b in p.items() if a not in("calculatedStartTime","calculatedStopTime","repeat","valid")} for p in j["plans"]]
            if s.mangle: s.mangle-=1; s.plans=s.plans[:1]
            return out(b"")
        s.cmds.append(path)
        if s.live:
            if path.endswith("start-charge"): s.status="10" if s.sig[20002]=="1" else "3"
            if path.endswith("stop-charge"): s.status="1"
        return out(b"")

@pytest.fixture(name='mock_bluetooth_adapters')
def _bt(): yield
@pytest.fixture(autouse=True)
def _on(enable_custom_integrations): yield
@pytest.fixture
def cloud():
    c=Cloud()
    with patch.object(api.FusionSolarClient,"settle",0), patch("requests.Session.request",lambda self,m,u,**k:c(m,u,**k)): yield c
CREDS={"username":"u","password":"secret","subdomain":"uni002eu5"}
async def setup(hass, tz="Europe/Zurich"):
    await hass.config.async_set_time_zone(tz)
    e=MockConfigEntry(domain=DOMAIN,unique_id="NE=2",data={**CREDS,"charger_dn":"NE=2","charger_name":"NS1"}); e.add_to_hass(hass)
    await hass.config_entries.async_setup(e.entry_id); await hass.async_block_till_done(); return e
def eid(hass,key): return next(x.entity_id for x in er.async_get(hass).entities.values() if x.platform==DOMAIN and x.translation_key==key)
def attrs(hass): return hass.states.get(eid(hass,"plans")).attributes

async def test_flow(hass, cloud):
    f=await hass.config_entries.flow.async_init(DOMAIN,context={"source":"user"})
    f=await hass.config_entries.flow.async_configure(f["flow_id"],CREDS)
    assert f["type"]=="create_entry" and f["data"]["charger_dn"]=="NE=2"
    await hass.async_block_till_done(); assert hass.states.get(eid(hass,"status")).state=="pv_charging"
    assert cloud.logins==2  # une seule connexion (deux etapes), session reprise

async def test_flow_captcha(hass, cloud, hass_client_no_auth):
    cloud.captcha=True
    f=await hass.config_entries.flow.async_init(DOMAIN,context={"source":"user"})
    f=await hass.config_entries.flow.async_configure(f["flow_id"],CREDS)
    assert f["step_id"]=="captcha" and cloud.logins==0
    url=re.search(r"\((.*)\)",f["description_placeholders"]["image"])[1]
    c=await hass_client_no_auth(); r=await c.get(url); assert r.status==200 and (await r.read()).startswith(b"\x89PNG")
    f=await hass.config_entries.flow.async_configure(f["flow_id"],{"code":"nope"}); assert f["errors"]=={"base":"wrong_code"}
    assert (await c.get(url)).status==404
    f=await hass.config_entries.flow.async_configure(f["flow_id"],{"code":"AB12"}); assert f["type"]=="create_entry"

async def test_expired_session_captcha_reauth(hass, cloud, freezer):
    e=await setup(hass); cloud.alive=False; cloud.captcha=True; n=cloud.logins
    await e.runtime_data.async_refresh(); await hass.async_block_till_done()
    fl=hass.config_entries.flow.async_progress(); assert len(fl)==1 and cloud.logins==n
    f=await hass.config_entries.flow.async_configure(fl[0]["flow_id"],{}); assert f["step_id"]=="captcha"
    f=await hass.config_entries.flow.async_configure(f["flow_id"],{"code":"AB12"}); assert f["reason"]=="reauth_successful"
    await hass.async_block_till_done(); assert hass.states.get(eid(hass,"mode")).state=="scheduled"

async def test_wrong_password(hass, cloud):
    cloud.wrong_pw=True
    f=await hass.config_entries.flow.async_init(DOMAIN,context={"source":"user"})
    f=await hass.config_entries.flow.async_configure(f["flow_id"],CREDS); assert f["errors"]=={"base":"invalid_auth"}

async def test_read_local(hass, cloud, freezer):
    freezer.move_to("2026-12-23 13:00:00+00:00"); await setup(hass); a=attrs(hass)
    assert [(c["debut"],c["fin"],c["mode"]) for c in a["creneaux"]]==[("08:00","22:00","solaire"),("22:01","07:59","normale")]
    assert a["decalage_minutes"]==0 and a["puissance_max"]==11

async def test_modes(hass, cloud):
    await setup(hass)
    for m,on,wm in(("pv_surplus",0,"1"),("scheduled",1,"1"),("charge_now",0,"0")):
        await hass.services.async_call("select","select_option",{"entity_id":eid(hass,"mode"),"option":m},blocking=True)
        assert cloud.on==on and cloud.sig[20002]==wm and pl.signature(cloud.plans)==pl.signature(PLANS)
        assert hass.states.get(eid(hass,"mode")).state==m

async def call(hass,slots,**k): await hass.services.async_call(DOMAIN,"set_schedule",{"slots":slots,**k},blocking=True)
async def test_edit_restore(hass, cloud, freezer):
    freezer.move_to("2026-12-23 13:00:00+00:00"); await setup(hass); a=attrs(hass)
    s=[{"id":0,"debut":"09:00","fin":"21:00","mode":"solaire","puissance":8},{"id":None,"debut":"21:00","fin":"09:00","mode":"normale","puissance":11}]
    await call(hass,s,version=a["version"])
    assert [(p["startTime"],p["stopTime"],p["maxChargePower"]) for p in cloud.plans]==[("08:01","20:00",8.0),("20:01","08:00",11.0)]
    assert cloud.on==1 and cloud.writes[-1]["plans"][0]["calculatedStartTime"]==801
    with pytest.raises(HomeAssistantError,match="changé"): await call(hass,s,version=a["version"])
    await hass.services.async_call(DOMAIN,"restore_schedule",{},blocking=True)
    assert pl.signature(cloud.plans)==pl.signature(PLANS)
    assert attrs(hass)["derniere_copie"] is None
    with pytest.raises(HomeAssistantError,match="Aucune copie"): await hass.services.async_call(DOMAIN,"restore_schedule",{},blocking=True)

@pytest.mark.parametrize("hour,status,stops",[(16,"3",1),(16,"11",0),(16,"10",0),(23,"3",0),(3,"3",0)])
async def test_scheduled_stops_forced_charge(hass, cloud, freezer, hour, status, stops):
    freezer.move_to(f"2026-12-23 {hour:02d}:12:00+00:00"); cloud.on=0; cloud.status=status; await setup(hass)
    await hass.services.async_call("select","select_option",{"entity_id":eid(hass,"mode"),"option":"scheduled"},blocking=True)
    assert cloud.on==1 and [c for c in cloud.cmds if c.endswith("stop-charge")].__len__()==stops

@pytest.mark.parametrize("status,mode,cmds",[("1","pv_surplus",["start-charge"]),("10","pv_surplus",[]),("3","pv_surplus",["stop-charge","start-charge"]),("0","pv_surplus",[]),
 ("1","charge_now",["start-charge"]),("4","charge_now",["start-charge"]),("3","charge_now",[]),("0","charge_now",[]),("5","charge_now",[])])
async def test_mode_engages_charger(hass, cloud, status, mode, cmds):
    cloud.status=status; cloud.live=True; await setup(hass)
    await hass.services.async_call("select","select_option",{"entity_id":eid(hass,"mode"),"option":mode},blocking=True)
    assert [c.rsplit("/",1)[1] for c in cloud.cmds]==cmds

async def test_breaker_watch(hass, cloud):
    from homeassistant.components.persistent_notification import _async_get_or_create_notifications as notes
    e=await setup(hass); assert hass.states.get(eid(hass,"breaker")).state=="24.0" and not notes(hass)
    await e.runtime_data.async_refresh(); assert not notes(hass)
    cloud.sig[20012]="16"; await e.runtime_data.async_refresh(); await hass.async_block_till_done()
    assert "de 24 à 16" in notes(hass)["borne_huawei_breaker"]["message"] and hass.states.get(eid(hass,"breaker")).state=="16.0"

async def test_undo_ignores_mode(hass, cloud):
    await setup(hass)
    await call(hass,[{"id":0,"debut":"09:00","fin":"21:00","mode":"solaire","puissance":8}])
    await hass.services.async_call("select","select_option",{"entity_id":eid(hass,"mode"),"option":"pv_surplus"},blocking=True)
    await hass.services.async_call(DOMAIN,"restore_schedule",{},blocking=True)
    assert pl.signature(cloud.plans)==pl.signature(PLANS) and cloud.on==0

async def test_history(hass, cloud):
    await setup(hass); g=lambda k: hass.states.get(eid(hass,k)).state
    assert (g("last_energy"),g("last_duration"),g("last_mode"),g("charge_count"))==("3.998","106.0","pv","124")
    assert g("last_start")=="2026-12-23T11:22:57+00:00"

async def test_history_down(hass, cloud):
    cloud.nohist=True; await setup(hass)
    assert hass.states.get(eid(hass,"last_energy")).state=="unknown" and hass.states.get(eid(hass,"status")).state=="pv_charging"

@pytest.mark.parametrize("s,m",[
 ([],"au moins"),
 ([{"debut":"08:00","fin":"20:00","mode":"solaire","puissance":11},{"debut":"19:00","fin":"22:00","mode":"normale","puissance":11}],"chevauchent"),
 ([{"debut":"08:00","fin":"20:00","mode":"solaire","puissance":12}],"puissance"),
 ([{"debut":"08:00","fin":"20:00","mode":"solaire","puissance":float("nan")}],"puissance"),
 ([{"debut":"25:00","fin":"20:00","mode":"solaire","puissance":11}],"invalide"),
 ([{"debut":"08:00","fin":"08:00","mode":"solaire","puissance":11}],"nulle")])
async def test_refused(hass, cloud, s, m):
    await setup(hass)
    with pytest.raises(HomeAssistantError,match=m): await call(hass,s)
    assert not cloud.writes

async def test_rollback(hass, cloud):
    await setup(hass); cloud.mangle=1
    with pytest.raises(HomeAssistantError,match="anciens plannings sont en place"): await call(hass,[{"id":0,"debut":"09:00","fin":"21:00","mode":"solaire","puissance":8},{"id":1,"debut":"21:01","fin":"08:59","mode":"normale","puissance":11}])
    assert pl.signature(cloud.plans)==pl.signature(PLANS) and cloud.on==1

async def test_dst(hass, cloud, freezer):
    freezer.move_to("2026-12-23 13:00:00+00:00"); e=await setup(hass)
    freezer.move_to("2027-04-01 13:00:00+00:00"); await e.runtime_data.async_refresh(); await hass.async_block_till_done()
    a=attrs(hass); assert a["decalage_minutes"]==60 and a["creneaux"][0]["debut"]=="09:00" and not cloud.writes
    await hass.services.async_call(DOMAIN,"realign_schedule",{},blocking=True); await hass.async_block_till_done()
    a=attrs(hass); assert a["decalage_minutes"]==0 and a["creneaux"][0]["debut"]=="08:00" and cloud.plans[0]["startTime"]=="06:00"

async def test_partial_days_midnight():
    p=[{**PLANS[1],"repeatPeriod":31,"startTime":"23:30","stopTime":"05:00"}]
    s=pl.to_local(p,60)[0]; assert s["debut"]=="00:30"
    assert pl.signature(pl.from_local([s],p,60,4,11))==pl.signature(p)
    with pytest.raises(pl.PlanError): pl.from_local([{**s,"debut":"01:30"}],p,60,4,11)

async def test_buttons_lock(hass, cloud):
    await setup(hass)
    for k in("start","stop","arm"): await hass.services.async_call("button","press",{"entity_id":eid(hass,k)},blocking=True)
    assert [c.rsplit("/",1)[1] for c in cloud.cmds]==["start-charge","stop-charge","confirm-auth"]
    await hass.services.async_call("select","select_option",{"entity_id":eid(hass,"cable_lock"),"option":"after_insert"},blocking=True); assert cloud.sig[20005]=="2"

async def test_card_served(hass, cloud, hass_client_no_auth):
    await setup(hass); c=await hass_client_no_auth(); r=await c.get("/borne_huawei/carte.js"); assert r.status==200 and "borne-huawei-card" in await r.text()
