const http = require("node:http");
const {readFileSync} = require("node:fs");
const path = require("node:path");

const common = {"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff","Referrer-Policy":"no-referrer"};
const policy = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'";
const shellFiles = new Map(["index.html","start.js","navigation.js","workbench.css"].map(name=>[name,
  () => readFileSync(path.join(__dirname,"assets",name))]));
const incoming = ["cookie","origin","referer","content-type","content-length","x-csrftoken","accept"];
const outgoing = ["set-cookie","content-type","x-audit-id","allow"];

async function openGateway(domain, domains, views) {
  const server = http.createServer();
  function handle(req, res) {
    const authority = "127.0.0.1:" + server.address().port;
    function send(status, type, body) {
      res.writeHead(status, {...common, "Content-Security-Policy":policy, "Content-Type":type});
      res.end(body);
    }
    if (req.headers.host !== authority) return send(403, "text/plain", "");
    const url = req.url;
    if (/^\/api\/[a-zA-Z0-9_-]+(?:\/[a-zA-Z0-9_-]+)*$/.test(url) && ["GET","POST"].includes(req.method)) {
      if ((req.method === "POST" || req.headers.origin) && req.headers.origin !== "http://"+authority)
        return send(403,"application/json",JSON.stringify({error:"forbidden"}));
      if (!views.has("cios-accounts"))
        return send(503,"application/json",JSON.stringify({error:"accounts_disabled"}));
      domains.port(domain).then(port=>{
        if (res.destroyed) return;
        const headers = {host:authority};
        for (const name of incoming) if (req.headers[name] !== undefined) headers[name] = req.headers[name];
        const upstream = http.request({hostname:"127.0.0.1",port,path:url,method:req.method,headers}, reply=>{
          const result = {...common};
          for (const name of outgoing) if (reply.headers[name] !== undefined) result[name] = reply.headers[name];
          res.writeHead(reply.statusCode, result);
          reply.on("error",()=>res.destroy());
          reply.pipe(res);
        });
        res.on("close",()=>upstream.destroy());
        upstream.on("error",()=>{ if (!res.headersSent && !res.destroyed) send(503,"application/json",JSON.stringify({error:"service_unavailable"})); });
        req.pipe(upstream);
      }).catch(()=>{ if (!res.destroyed) send(503,"application/json",JSON.stringify({error:"service_unavailable"})); });
      return;
    }
    if (req.method !== "GET") return send(405,"text/plain","");
    if (url === "/app/events") {
      res.writeHead(200,{...common,"Content-Type":"text/event-stream"});
      const unsubscribe = views.onChange(revision=>res.write("data: "+revision+"\n\n"));
      res.on("close", unsubscribe);
      return;
    }
    const page = /^\/(app|family)\/(config)?$/.exec(url);
    if (page && (page[1] === "app" || domain === "family")) {
      if (page[2]) return send(200,"application/json",JSON.stringify(views.config(domain,page[1]==="app"?"workbench":"family")));
      return send(200,"text/html; charset=utf-8",shellFiles.get("index.html")());
    }
    const file = url.startsWith("/shell/") && url.slice("/shell/".length);
    if (file && shellFiles.has(file) && file !== "index.html")
      return send(200,file.endsWith(".js")?"text/javascript; charset=utf-8":"text/css; charset=utf-8",shellFiles.get(file)());
    const asset = url.startsWith("/plugins/") && views.asset(url);
    if (asset) return send(200,"text/javascript; charset=utf-8",asset);
    send(404,"text/plain","");
  }
  server.on("request",(req,res)=>{
    try { handle(req,res); } catch { res.writeHead(500,common); res.end(); }
  });
  await new Promise((resolve,reject)=>server.once("error",reject).listen(0,"127.0.0.1",resolve));
  return {url:"http://127.0.0.1:"+server.address().port+"/app/#desk",
    close(){server.close(); server.closeAllConnections();}};
}
module.exports = {openGateway};
