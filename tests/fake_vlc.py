"""A stand-in for VLC on the Apple TV, copied from how VLC 3.7.4 behaves (VLCPlayerControlWebSocket.m).

Run it with a port: python tests/fake_vlc.py 8099. Settings: CRASH=ended or CRASH=seek (VLC quits), NOMENU=1 (the back
button does nothing), DUR (length in ms). /_log shows what it received, /_menu is the back button, /_launch opens VLC,
/_remote?do=pause|play|seek is the TV remote, and /_end closes the video on the TV.
"""
import asyncio, json, time, sys
from aiohttp import web, ClientSession
st={'url':None,'playing':False,'t':0,'at':0,'log':[]}
DUR=int(__import__('os').environ.get('DUR','600000'))
socks=set()
import os
CRASH=os.environ.get('CRASH','')  # ended / seek
alive=[True]; born=[0]
async def crash(why):
    st['log'].append(['CRASH',why]); alive[0]=False; st.update(url=None,playing=False)
    for w in list(socks): w._req.transport.abort()
async def menu(r):
    st['log'].append(['MENU'])
    if not os.environ.get('NOMENU') and st['url']: ended[0]=time.time(); await push({'type':'ended'}); st.update(url=None,playing=False)
    return web.Response()
async def launch(r):
    if not alive[0]: await asyncio.sleep(1); alive[0]=True; st['log'].append(['LAUNCHED'])
    return web.Response()
def now(): return min(DUR, st['t']+((time.time()-st['at'])*1000 if st['playing'] else 0))
async def push(d):
    if st['url']:
        for w in list(socks): await w.send_bytes(json.dumps(d).encode())
ended=[0]
async def opened(url):
    if time.time()-ended[0]<1.2: st['log'].append(['NOPICTURE'])
    st['log'].append(['open',url])
    async with ClientSession() as s:
        async with s.get(url,headers={'Range':'bytes=0-999'}) as r: st['log'].append(['fetch',r.status,len(await r.content.read(1000)),r.headers.get('Content-Range')])
    await asyncio.sleep(.5); st.update(url=url,playing=True,t=0,at=time.time()); born[0]=time.time(); await push({'type':'play','currentTime':0})
async def root(req):
    if not alive[0]: req.transport.abort(); return web.Response(status=500)
    if req.headers.get('Upgrade','').lower()!='websocket': return web.Response(text='<title>VLC</title> VLC media player')
    ws=web.WebSocketResponse(); await ws.prepare(req); socks.add(ws)
    async for m in ws:
        d=json.loads(m.data); k=d['type']
        if k!='playing': st['log'].append(['ws',d])
        if k=='playing': await push({'type':'playing','currentTime':int(now()),'media':{'id':'x','title':'t','duration':DUR if time.time()-born[0]>2 else 0}} if st['playing'] else {})
        elif k=='play' and st['url']: st.update(playing=True,at=time.time()); await push({'type':'play','currentTime':int(now())})
        elif k=='pause': st.update(t=now(),playing=False); await push({'type':'pause','currentTime':int(st['t'])})
        elif k=='seekTo' and ((CRASH=='seek' and ['CRASH','seek'] not in st['log']) or time.time()-born[0]<2): await crash('seek'); CRASHED=1
        elif k=='seekTo': st.update(t=d['currentTime'],at=time.time()); await push({'type':'seekTo','currentTime':st['t']})
        elif k=='ended' and CRASH=='ended' and st['url']: await crash('ended')
        elif k=='ended': ended[0]=time.time(); st.update(url=None,playing=False)
        elif k=='openURL' and not st['playing']: asyncio.create_task(opened(d['url']))
    socks.discard(ws); return ws
async def deeplink(req):  # what the Companion launch would hand to VLC
    from urllib.parse import urlsplit,parse_qs
    q=parse_qs(urlsplit((await req.json())['link']).query); st['log'].append(['deeplink',{k:v[0] for k,v in q.items()}])
    if 'sub' in q:
        async with ClientSession() as s:
            async with s.get(q['sub'][0]) as r: st['log'].append(['subs',r.status,(await r.text())[:120]])
    asyncio.create_task(opened(q['url'][0])); return web.Response()
async def remote(r):
    d=r.query['do']; st['log'].append(['REMOTE',d])
    if d=='pause': st.update(t=now(),playing=False); await push({'type':'pause','currentTime':int(st['t'])})
    if d=='play': st.update(playing=True,at=time.time()); await push({'type':'play','currentTime':int(now())})
    if d=='seek': st.update(t=int(r.query['to']),at=time.time()); await push({'type':'seekTo','currentTime':int(now())})
    return web.Response()
async def beat(app):
    async def go():
        while True:
            await asyncio.sleep(.25)
            if st['playing']: await push({'type':'seekTo','currentTime':int(now()),'media':{'id':'x'}})
    app['beat']=asyncio.create_task(go())
async def end(r): await push({'type':'ended'}); st.update(url=None,playing=False); st['log'].append(['closed on tv']); return web.Response()
async def logs(r): return web.json_response(st)
a=web.Application(); a.router.add_post('/_deeplink',deeplink); a.router.add_get('/_log',logs); a.router.add_get('/_end',end); a.router.add_get('/_remote',remote); a.on_startup.append(beat); a.router.add_get('/',root); a.router.add_get('/_launch',launch); a.router.add_get('/_menu',menu)
web.run_app(a,host="127.0.0.1",port=int(sys.argv[1]),print=None)
