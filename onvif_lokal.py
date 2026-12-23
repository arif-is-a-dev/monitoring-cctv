import http.client,xml.etree.ElementTree as E
from urllib.parse import urlsplit
def get_uri(ip, light=False):
    def call(url,ns,action,body=''):
     u=urlsplit(url)
     if u.hostname!=ip or u.scheme!='http': raise ValueError('Alamat layanan berbeda')
     c=http.client.HTTPConnection(ip,u.port or 80,timeout=5)
     n='http://www.onvif.org/ver10/'+ns+'/wsdl'
     xml=f'<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" xmlns:t="{n}" xmlns:tt="http://www.onvif.org/ver10/schema"><s:Body><t:{action}>{body}</t:{action}></s:Body></s:Envelope>'
     c.request('POST',u.path,xml,{'Content-Type':f'application/soap+xml; charset=utf-8; action="{n}/{action}"'})
     r=c.getresponse();
     if r.status!=200:raise ValueError()
     doc=E.fromstring(r.read(500000))
     if doc.find('.//{*}Fault') is not None:raise ValueError('SOAP fault')
     return doc
    d=call('http://'+ip+'/onvif/device_service','device','GetCapabilities','<t:Category>Media</t:Category>')
    url=d.findtext('.//{*}Media/{*}XAddr')
    if not url:raise ValueError('No media service')
    profiles=call(url,'media','GetProfiles').findall('.//{*}Profiles')
    if not profiles:
        raise ValueError('No profile')
    p=min(profiles,key=lambda item:int(item.findtext('.//{*}Width') or 9999)) if light else profiles[0]
    if p is None:raise ValueError('No profile')
    from xml.sax.saxutils import escape
    uri=call(url,'media','GetStreamUri','<t:StreamSetup><tt:Stream>RTP-Unicast</tt:Stream><tt:Transport><tt:Protocol>RTSP</tt:Protocol></tt:Transport></t:StreamSetup><t:ProfileToken>'+escape(p.get('token'))+'</t:ProfileToken>').findtext('.//{*}Uri')
    
    if not uri or urlsplit(uri).hostname!=ip or urlsplit(uri).scheme!='rtsp':
        raise ValueError("Alamat video tidak sesuai")
    return uri

