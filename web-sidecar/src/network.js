import { lookup as dnsLookup } from 'node:dns/promises';
import net from 'node:net';
import tls from 'node:tls';
import ipaddr from 'ipaddr.js';
import { Agent, fetch } from 'undici';
import { FetchError, throwIfAborted, withSignal } from './fetch-error.js';

export const USER_AGENT = 'XiaowaAssistant/1.0';
const SENSITIVE_PARAM = /^(?:password|passwd|pwd|cookie|authorization|access[_-]?token|refresh[_-]?token|id[_-]?token|token|session(?:id)?|sourceid[_-]?(?:tgc|tgt)|castgc|jsessionid|jw[_-]?session|ticket|sso|code|signature|api[_-]?key|secret)$/i;

function hostOf(url) { return url.hostname.replace(/^\[|\]$/g, ''); }

export function isPublicAddress(address) {
  try {
    if (address.includes('%')) return false;
    const parsed = ipaddr.parse(address);
    if (parsed.range() !== 'unicast') return false;
    // Only currently allocated global unicast IPv6; transition/tunnel ranges are excluded above.
    return parsed.kind() === 'ipv4' || parsed.match(ipaddr.parse('2000::'), 3);
  } catch { return false; }
}

function canonicalAddress(address) {
  const parsed = ipaddr.parse(address);
  return parsed.kind() === 'ipv6' && parsed.isIPv4MappedAddress() ? parsed.toIPv4Address().toString() : parsed.toNormalizedString();
}

export function parsePublicUrl(value) {
  if (typeof value !== 'string' || !value || value.length > 2048) throw new FetchError('WEB_INVALID_URL');
  let url;
  try { url = new URL(value); } catch { throw new FetchError('WEB_INVALID_URL'); }
  const host = hostOf(url).toLowerCase().replace(/\.$/, '');
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.port ||
      !host || /^(?:localhost|metadata|metadata\.google\.internal)$/.test(host) || /\.(?:localhost|local|internal|lan|home)$/.test(host) ||
      [...url.searchParams.keys()].some(key => SENSITIVE_PARAM.test(key)) ||
      (net.isIP(host) && !isPublicAddress(host))) throw new FetchError('WEB_BLOCKED_URL');
  url.hash = '';
  return url;
}

export function parseRedirectUrl(location, current) {
  const next = new URL(location, current);
  const sameHostUpgrade = current.protocol === 'http:' && next.protocol === 'https:'
    && next.hostname === current.hostname && !next.port;
  if (next.origin !== current.origin && !sameHostUpgrade) throw new FetchError('WEB_REDIRECT_BLOCKED');
  return parsePublicUrl(next.href);
}

export async function resolvePublic(url, {lookup = dnsLookup, signal} = {}) {
  parsePublicUrl(url.href);
  throwIfAborted(signal);
  const host = hostOf(url);
  let addresses;
  try {
    addresses = net.isIP(host) ? [{address: host, family: net.isIP(host)}] : await withSignal(lookup(host, {all:true, verbatim:true}), signal);
  } catch (error) {
    throwIfAborted(signal);
    throw error instanceof FetchError ? error : new FetchError('WEB_PROVIDER_ERROR');
  }
  if (!Array.isArray(addresses) || !addresses.length || addresses.some(item => !item || !isPublicAddress(item.address) || net.isIP(item.address) !== item.family)) {
    throw new FetchError('WEB_BLOCKED_URL');
  }
  // IPv4 first for hosts with an unreachable IPv6 route. Every DNS answer was checked above.
  return addresses.find(item => item.family === 4) ?? addresses[0];
}

export function createPinnedConnector(url, pin, {netConnect = net.connect, tlsConnect = tls.connect, signal} = {}) {
  return (_options, callback) => {
    let socket, finished = false;
    const host = hostOf(url);
    const finish = error => {
      if (finished) return;
      finished = true;
      signal?.removeEventListener('abort', abort);
      if (error) { socket?.destroy(); callback(error, null); }
      else callback(null, socket);
    };
    const abort = () => finish(signal.reason instanceof FetchError ? signal.reason : new FetchError('WEB_ABORTED'));
    try {
      throwIfAborted(signal);
      if (!isPublicAddress(pin.address)) throw new FetchError('WEB_BLOCKED_URL');
      const options = {host:pin.address, port:url.protocol === 'https:' ? 443 : 80, family:pin.family};
      socket = url.protocol === 'https:' ? tlsConnect({
        ...options, servername:net.isIP(host) ? undefined : host, rejectUnauthorized:true,
        checkServerIdentity:(_name, cert) => tls.checkServerIdentity(host, cert), ALPNProtocols:['http/1.1'],
      }) : netConnect(options);
      socket.once('error', () => finish(new FetchError('WEB_PROVIDER_ERROR')));
      socket.once(url.protocol === 'https:' ? 'secureConnect' : 'connect', () => {
        try {
          if (!socket.remoteAddress || canonicalAddress(socket.remoteAddress) !== canonicalAddress(pin.address)) {
            throw new FetchError('WEB_BLOCKED_URL');
          }
          finish();
        } catch { finish(new FetchError('WEB_BLOCKED_URL')); }
      });
      signal?.addEventListener('abort', abort, {once:true});
      if (signal?.aborted) abort();
      return socket;
    } catch (error) { finish(error instanceof FetchError ? error : new FetchError('WEB_PROVIDER_ERROR')); }
  };
}

export async function requestPublic(url, {signal, lookup = dnsLookup} = {}) {
  const pin = await resolvePublic(url, {lookup, signal});
  // A new dispatcher per request never consults environment proxies or reuses an unverified peer.
  const dispatcher = new Agent({connect:createPinnedConnector(url, pin, {signal}), connections:1, pipelining:0, maxHeaderSize:16384});
  try {
    const response = await fetch(url, {
      method:'GET', redirect:'manual', credentials:'omit', dispatcher, signal,
      headers:{'user-agent':USER_AGENT, accept:'text/html,text/plain;q=0.9', 'accept-encoding':'gzip, deflate, br'},
    });
    return {response, peerIpVerified:true, close:() => dispatcher.destroy()};
  } catch (error) {
    await dispatcher.destroy();
    throwIfAborted(signal);
    if (error?.cause instanceof FetchError) throw error.cause;
    throw error instanceof FetchError ? error : new FetchError('WEB_PROVIDER_ERROR');
  }
}
