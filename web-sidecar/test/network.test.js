import test from 'node:test';
import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import net from 'node:net';
import tls from 'node:tls';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { execFileSync } from 'node:child_process';
import { parsePublicUrl, resolvePublic, createPinnedConnector, requestPublic } from '../src/network.js';

test('unsafe destinations are refused before any outbound request', async () => {
  for (const value of ['file:///etc/passwd', 'http://u:p@example.com/', 'http://example.com:8000/', 'http://example.com/?access_token=secret', 'http://localhost/', 'http://169.254.169.254/', 'http://127.1/', 'http://[::ffff:127.0.0.1]/']) {
    await assert.rejects(async () => resolvePublic(parsePublicUrl(value)), { code: 'WEB_BLOCKED_URL' });
  }
});

test('every DNS answer must be public, including mapped and special IPv6', async () => {
  for (const ip of ['10.1.2.3', '100.64.0.1', '192.0.2.1', '::1', 'fc00::1', 'fe80::1', '2001:db8::1', '::ffff:8.8.8.8', '2002:0808:0808::1']) {
    await assert.rejects(resolvePublic(new URL('https://example.com/'), { lookup: async () => [{address: '8.8.8.8', family: 4}, {address: ip, family: ip.includes(':') ? 6 : 4}] }), {code: 'WEB_BLOCKED_URL'});
  }
  assert.equal((await resolvePublic(new URL('https://example.com/'), { lookup: async () => [{address: '8.8.8.8', family: 4}] })).address, '8.8.8.8');
});

test('connector uses only pinned IP and retains original TLS hostname verification', async () => {
  let options;
  const socket = new EventEmitter();
  socket.remoteAddress = '8.8.8.8'; socket.destroy = () => {};
  const connector = createPinnedConnector(new URL('https://example.com/'), {address:'8.8.8.8', family:4}, {
    tlsConnect: (value) => { options = value; queueMicrotask(() => socket.emit('secureConnect')); return socket; },
  });
  await new Promise((resolve, reject) => connector({}, (error, connected) => error ? reject(error) : resolve(connected)));
  assert.equal(options.host, '8.8.8.8');
  assert.equal(options.servername, 'example.com');
  assert.equal(options.rejectUnauthorized, true);
  assert.ok(options.checkServerIdentity('8.8.8.8', {subjectaltname:'DNS:wrong.example'}));
});

test('peer mismatch fails before HTTP can use the socket', async () => {
  let destroyed = false;
  const socket = new EventEmitter(); socket.remoteAddress = '127.0.0.1'; socket.destroy = () => { destroyed = true; };
  const connector = createPinnedConnector(new URL('http://example.com/'), {address:'8.8.8.8', family:4}, {
    netConnect: () => { queueMicrotask(() => socket.emit('connect')); return socket; },
  });
  await assert.rejects(new Promise((resolve, reject) => connector({}, (error, value) => error ? reject(error) : resolve(value))), {code:'WEB_BLOCKED_URL'});
  assert.equal(destroyed, true);
});

test('blocked DNS never reaches a server or dispatcher', async () => {
  await assert.rejects(requestPublic(new URL('https://example.com/'), { lookup: async () => [{address:'127.0.0.1', family:4}] }), {code:'WEB_BLOCKED_URL'});
});

test('an actual socket reaching the wrong peer is destroyed without HTTP bytes', async () => {
  let bytes = 0;
  const sockets = new Set();
  const server = net.createServer(socket => { sockets.add(socket); socket.on('data',data=>bytes+=data.length); socket.on('close',()=>sockets.delete(socket)); });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  try {
    const connector=createPinnedConnector(new URL('http://example.com/'),{address:'8.8.8.8',family:4},{
      netConnect:options=>{assert.equal(options.host,'8.8.8.8');return net.connect({host:'127.0.0.1',port:server.address().port});},
    });
    await assert.rejects(new Promise((resolve,reject)=>connector({},(error,socket)=>error?reject(error):resolve(socket))),{code:'WEB_BLOCKED_URL'});
    assert.equal(bytes,0);
  }finally{for(const socket of sockets)socket.destroy();await new Promise(resolve=>server.close(resolve));}
});

test('DNS that never completes remains bounded by caller cancellation', async () => {
  const controller=new AbortController();
  const pending=resolvePublic(new URL('https://example.com/'),{lookup:()=>new Promise(()=>{}),signal:controller.signal});
  controller.abort();
  await assert.rejects(pending,{code:'WEB_ABORTED'});
});

test('school session identifiers cannot leave in URL query parameters', async () => {
  for(const name of ['SOURCEID_TGC','SOURCEID_TGT','CASTGC','JSESSIONID','jw_session']){
    await assert.rejects(async()=>parsePublicUrl('https://example.com/?'+name+'=private-value'),{code:'WEB_BLOCKED_URL'});
  }
});

test('real TLS certificate name is checked against original host before HTTP', async () => {
  const directory=await mkdtemp(join(tmpdir(),'xiaowa-fetch-tls-'));
  let server; const sockets=new Set(); let bytes=0;
  try{
    const certPath=join(directory,'cert.pem'),keyPath=join(directory,'key.pem');
    execFileSync('openssl',['req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=wrong.example','-addext','subjectAltName=DNS:wrong.example','-keyout',keyPath,'-out',certPath],{stdio:'ignore'});
    const cert=await readFile(certPath),key=await readFile(keyPath);
    server=tls.createServer({cert,key},socket=>{socket.on('data',data=>bytes+=data.length);});
    server.on('connection',socket=>{sockets.add(socket);socket.on('close',()=>sockets.delete(socket));});
    server.on('tlsClientError',()=>{});
    await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
    const connector=createPinnedConnector(new URL('https://example.com/'),{address:'8.8.8.8',family:4},{
      tlsConnect:options=>tls.connect({...options,host:'127.0.0.1',port:server.address().port,ca:cert}),
    });
    // A missing hostname check would continue to the distinct peer-mismatch guard instead.
    await assert.rejects(new Promise((resolve,reject)=>connector({},(error,socket)=>error?reject(error):resolve(socket))),{code:'WEB_PROVIDER_ERROR'});
    assert.equal(bytes,0);
  }finally{
    for(const socket of sockets)socket.destroy();
    if(server)await new Promise(resolve=>server.close(resolve));
    await rm(directory,{recursive:true,force:true});
  }
});
