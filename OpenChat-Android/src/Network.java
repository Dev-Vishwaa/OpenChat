package app.openchat.mobile;

import android.graphics.BitmapFactory;
import java.io.*;
import java.net.*;
import javax.net.ssl.HttpsURLConnection;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;
import org.jsoup.Jsoup;
import org.jsoup.nodes.*;
import org.json.*;

final class Network {
    interface Events {void token(String id,String text);}
    static final String NV="https://integrate.api.nvidia.com/v1/chat/completions";
    static final String GM="https://generativelanguage.googleapis.com/v1beta/openai/chat/completions";
    static final String IMG="https://ai.api.nvidia.com/v1/genai/black-forest-labs/flux-3-image-klein";
    final Store store;
    final Map<String,HttpsURLConnection> calls=new ConcurrentHashMap<>();
    final Events events;
    Network(Store s,Events e){store=s;events=e;}
    void stop(String id){HttpsURLConnection c=calls.remove(id);if(c!=null)c.disconnect();}
    void stopAll(){for(String id:calls.keySet()) stop(id);}
    static URL publicUrl(String url)throws Exception{
        URI u=new URI(url);
        if(!"https".equalsIgnoreCase(u.getScheme())||u.getHost()==null||u.getUserInfo()!=null||
                (u.getPort()!=-1 && u.getPort()!=443))throw new IOException("Open a public HTTPS page.");
        for(InetAddress a:InetAddress.getAllByName(u.getHost())){
            if(a.isAnyLocalAddress()||a.isLoopbackAddress()||a.isLinkLocalAddress()||a.isSiteLocalAddress()||
                    a.isMulticastAddress() || (a.getAddress().length==16 && (a.getAddress()[0]&254)==252))
                throw new IOException("This address is not a public page.");
        }
        return u.toURL();
    }
    HttpsURLConnection open(String id,URL url,int readMs)throws Exception{
        HttpsURLConnection c=(HttpsURLConnection)url.openConnection();
        c.setConnectTimeout(15000);
        c.setReadTimeout(readMs);
        c.setInstanceFollowRedirects(false);
        c.setUseCaches(false);
        c.setRequestProperty("Accept-Encoding","identity");
        calls.put(id,c);
        return c;
    }
    static void check(HttpsURLConnection c)throws IOException{
        int n=c.getResponseCode();
        if(n>=200&&n<300)return;
        String hint=n==401||n==403?"Access denied. Check provider permissions and the selected key.":
                n==429?"Rate limited. Wait for the provider's quota to reset.":
                n==404?"Page or selected model unavailable.":
                n==400?"Check the model name, supported options and context length.":
                n>=500?"Service temporarily unavailable. Try again.":"Request failed.";
        throw new IOException("HTTP "+n+". "+hint);
    }
    private HttpsURLConnection request(String id,String endpoint,String key,JSONObject payload,boolean stream)throws Exception{
        HttpsURLConnection c=open(id,new URL(endpoint),135000);
        c.setRequestMethod("POST");c.setDoOutput(true);
        c.setRequestProperty("Authorization","Bearer "+key);
        c.setRequestProperty("Accept",stream?"text/event-stream":"application/json");
        c.setRequestProperty("Content-Type","application/json");
        byte[] data=payload.toString().getBytes(StandardCharsets.UTF_8);
        c.setFixedLengthStreamingMode(data.length);
        try(OutputStream os=c.getOutputStream()){os.write(data);}
        check(c);
        return c;
    }
    JSONObject chat(String id,JSONObject args)throws Exception{
        boolean gemini="gemini".equals(args.getString("provider"));
        String key=store.key(gemini?"gemini":"nvidia",args.optString("bot"));
        JSONObject payload=new JSONObject().put("model",args.getString("model")).put("messages",args.getJSONArray("messages"))
                .put("temperature",args.optDouble("temperature",0.4)).put("stream",true)
                .put("max_tokens",Math.max(64,Math.min(16384,args.optInt("max",4096))));
        if(!gemini && args.getString("model").contains("nemotron"))
            payload.put("chat_template_kwargs",new JSONObject().put("enable_thinking",args.optBoolean("think")));
        HttpsURLConnection c=request(id,gemini?GM:NV,key,payload,true);
        return decode(c.getInputStream(),id,events,()->calls.containsKey(id));
    }
    static JSONObject decode(InputStream input,String id,Events events,java.util.function.BooleanSupplier live)throws Exception{
        StringBuilder answer=new StringBuilder(),delta=new StringBuilder();
        long last=0;
        int tokens=0;
        boolean finished=false;
        try(BufferedReader reader=new BufferedReader(new InputStreamReader(input,StandardCharsets.UTF_8))){
            for(String line;(line=reader.readLine())!=null;){
                if(!live.getAsBoolean())throw new IOException("Stopped");
                if(!line.startsWith("data:"))continue;
                String data=line.substring(5).trim();
                if(data.equals("[DONE]")){finished=true;break;}
                if(data.isEmpty())continue;
                JSONObject entry=new JSONObject(data);
                if(entry.has("error"))throw new IOException("Model stopped before completing its answer.");
                JSONObject usage=entry.optJSONObject("usage");
                if(usage!=null)tokens=usage.optInt("total_tokens");
                JSONArray items=entry.optJSONArray("choices");
                if(items==null||items.length()==0)continue;
                JSONObject item=items.getJSONObject(0),d=item.optJSONObject("delta");
                if(!item.isNull("finish_reason")){
                    String reason=item.optString("finish_reason");
                    if("length".equals(reason))throw new IOException("Output limit reached. Shorten the request or switch to Precise.");
                    if("content_filter".equals(reason))throw new IOException("Response filtered by provider.");
                    finished=true;
                }
                if(d==null||d.isNull("content"))continue;
                String text=d.optString("content","");
                answer.append(text);delta.append(text);
                if(answer.length()>150000)throw new IOException("Response too large.");
                if(System.currentTimeMillis()-last>70){
                    events.token(id,delta.toString());delta.setLength(0);last=System.currentTimeMillis();
                }
            }
        }
        if(delta.length()>0)events.token(id,delta.toString());
        if(!finished || answer.toString().trim().isEmpty())throw new IOException("Empty or interrupted model response. Retry the turn.");
        return new JSONObject().put("text",answer.toString()).put("tokens",tokens);
    }

    JSONObject nvidiaImage(String id,JSONObject args)throws Exception{
        String prompt=args.getString("prompt");
        HttpsURLConnection c=request(id,IMG,store.key("nvidia",args.optString("bot")),
                new JSONObject().put("prompt",prompt).put("width",1024).put("height",1024),false);
        byte[] raw=Store.read(c.getInputStream(),24<<20);
        if(c.getContentType()!=null && c.getContentType().contains("json")){
            JSONObject art=new JSONObject(new String(raw,StandardCharsets.UTF_8)).getJSONArray("artifacts").getJSONObject(0);
            if(!art.optString("finishReason").equals("SUCCESS"))throw new IOException("The image provider did not return an image.");
            raw=Store.bytes(art.getString("base64"));
        }
        BitmapFactory.Options opt=new BitmapFactory.Options();
        opt.inJustDecodeBounds=true;
        BitmapFactory.decodeByteArray(raw,0,raw.length,opt);
        if(opt.outWidth<=0||opt.outHeight<=0||opt.outWidth>4096||opt.outHeight>4096)throw new IOException("Invalid image.");
        return Artwork.decode(raw);
    }
    static String trim(String s,int max){return s.substring(0,Math.min(s.length(),max));}
    JSONObject readPage(String id,String url,int timeout)throws Exception {
        long deadline=android.os.SystemClock.elapsedRealtime()+Math.max(500,Math.min(24000,timeout));
        for(int redirects=0;redirects<4;redirects++){
            int left=(int)(deadline-android.os.SystemClock.elapsedRealtime());
            if(left<=0)throw new SocketTimeoutException();
            HttpsURLConnection c=open(id,publicUrl(url),Math.min(11000,left));
            c.setConnectTimeout(Math.min(7500,left));
            c.setRequestProperty("User-Agent","OpenChat Android/1.0 (article reader)");
            if(c.getResponseCode()/100==3){
                String loc=c.getHeaderField("Location");
                if(loc==null)break;
                url=new URL(c.getURL(),loc).toString();
                c.disconnect();continue;
            }
            check(c);
            String type=c.getContentType();
            if(type==null||(!type.contains("html")&&!type.contains("text/plain")))throw new IOException("Select a text or HTML page.");
            Document doc=Jsoup.parse(new ByteArrayInputStream(Store.read(c.getInputStream(),3<<20)),null,url);
            if(SearchResults.blocked(doc)||doc.title().matches("(?i)^(access denied|just a moment|attention required|are you a robot|sign in|captcha|human verification)\\b.*"))
                throw new IOException("Page unavailable for public reading.");
            if("search.brave.com".equalsIgnoreCase(c.getURL().getHost())&&c.getURL().getPath().startsWith("/go/")){
                // Read the public destination through the same URL checks as every other result.
                Element destination=doc.selectFirst("a.destination[href]");
                String next=destination==null?"":SearchResults.target(destination.absUrl("href"));
                if(next.isEmpty()||!next.equals(SearchResults.target(destination.text().trim()))||
                     "search.brave.com".equalsIgnoreCase(new URI(next).getHost()))
                     throw new IOException("The original website could not be identified.");
                url=next;c.disconnect();continue;
            }
            Element date=doc.selectFirst("meta[property=article:published_time],meta[name=date],meta[itemprop=datePublished]");
            doc.select("nav,aside,script,style,noscript,footer,form,iframe,svg").remove();
            Element content=doc.selectFirst("article,main,[role=main]");
            if(content==null || content.text().length()<200)content=doc.body();
            JSONObject article=new JSONObject().put("url",url).put("title",trim(doc.title(),200)).put("age",date==null?"":trim(date.attr("content"),32));
            if("en.wikipedia.org".equalsIgnoreCase(c.getURL().getHost())){
                Element official=doc.selectFirst(".infobox .url a.external[href], .infobox tr:has(th:matchesOwn((?i)^website$)) a.external[href]");
                if(official!=null)article.put("official",SearchResults.target(official.absUrl("href")));
            }
            return article
                    .put("text",trim(content.wholeText().replaceAll("[ \\t]+"," ").replaceAll("\\n\\s*\\n","\n"),20000));
        }
        throw new IOException("The page redirected too many times.");
    }
    JSONArray search(String id,JSONObject args)throws Exception{
        String name=args.optString("engine","Google");
        String q=trim(args.getString("query").trim(),340);
        if(q.isEmpty())throw new IOException("Enter some search terms.");
        int limit=Math.max(1,Math.min(8,args.optInt("limit",7)));
        String encoded=URLEncoder.encode(q,"UTF-8"),endpoint;
        boolean html=false;
        switch(name){
            case "Google":html=true;endpoint="https://www.google.com/search?hl=en&num="+limit+"&q="+encoded;break;
            case "DuckDuckGo":html=true;endpoint="https://html.duckduckgo.com/html/?q="+encoded;break;
            case "Wikipedia":endpoint="https://en.wikipedia.org/w/rest.php/v1/search/page?limit="+limit+"&q="+encoded;break;
            case "Bing RSS":endpoint="https://www.bing.com/search?format=rss&q="+encoded;break;
            case "Brave web":html=true;endpoint="https://search.brave.com/search?q="+encoded;break;
            case "DuckDuckGo Lite":html=true;endpoint="https://lite.duckduckgo.com/lite/?q="+encoded;break;
            case "Google Patents":endpoint="https://patents.google.com/xhr/query?exp=&url="+URLEncoder.encode("q="+encoded,"UTF-8");break;
            case "Crossref":endpoint="https://api.crossref.org/works?select=title,URL&rows="+limit+"&query="+encoded;break;
            case "Semantic Scholar":endpoint="https://api.semanticscholar.org/graph/v1/paper/search?fields=title,url&limit="+limit+"&query="+encoded;break;
            case "OpenAlex":endpoint="https://api.openalex.org/works?per_page="+limit+"&search="+encoded;break;
            case "arXiv":endpoint="https://export.arxiv.org/api/query?start=0&max_results="+limit+"&search_query=all%3A"+encoded;break;
            default:throw new IOException("Unknown search engine.");
        }
        HttpsURLConnection c=open(id,new URL(endpoint),6800);
        c.setConnectTimeout(5500);
        c.setRequestProperty("User-Agent","OpenChat/1.1");
        c.setRequestProperty("Accept",html?"text/html":"Bing RSS".equals(name)?"application/rss+xml, text/xml":"arXiv".equals(name)?"application/atom+xml":"application/json");
        if(c.getResponseCode()!=200)throw new IOException(name+" unavailable (HTTP "+c.getResponseCode()+").");
        byte[] data=Store.read(c.getInputStream(),2<<20);
        if(!html)return SearchResults.index(name,new String(data,StandardCharsets.UTF_8),limit);
        if(c.getContentType()==null||!c.getContentType().toLowerCase(Locale.ROOT).contains("text/html"))
            throw new IOException("No search page returned.");
        return SearchResults.html(Jsoup.parse(new ByteArrayInputStream(data),null,endpoint),name,limit);
    }
    JSONArray patents(String id,String terms)throws Exception{
        // Keep the source restriction independent of model-produced query syntax.
        LinkedHashSet<String> words=new LinkedHashSet<>();
        for(String token:terms.toLowerCase(Locale.ROOT).split("[^\\p{L}\\p{N}-]+")){
            if(token.length()<2||token.length()>42||Arrays.asList("and","or","not","patents","patent","src","pat").contains(token))continue;
            words.add(token);
            if(words.size()==5)break;
        }
        if(words.isEmpty())throw new IOException("Include a technical term or a patent number.");
        String query="SRC:PAT AND "+String.join(" AND ",words);
        URL url=new URL("https://www.ebi.ac.uk/europepmc/webservices/rest/search?format=json&resultType=core&pageSize=10&query="+URLEncoder.encode(query,"UTF-8"));
        HttpsURLConnection c=open(id,url,22000);
        c.setRequestProperty("Accept","application/json");check(c);
        JSONObject data=new JSONObject(new String(Store.read(c.getInputStream(),4<<20),StandardCharsets.UTF_8));
        JSONArray list=data.getJSONObject("resultList").optJSONArray("result"),result=new JSONArray();
        if(list!=null)for(int i=0;i<list.length();i++){
            JSONObject record=list.getJSONObject(i);
            String number=record.optString("id",""),title=Jsoup.parse(record.optString("title","")).text();
            String summary=Jsoup.parse(record.optString("abstractText","")).text();
            if(!"PAT".equals(record.optString("source"))||!number.matches("[A-Za-z0-9.-]+")||summary.length()<60)continue;
            String year=record.optString("pubYear","");
            result.put(new JSONObject().put("url","https://europepmc.org/article/PAT/"+number)
                .put("title",number+" · "+trim(title,170)).put("age",year).put("record",number)
                .put("text","Europe PMC patent record "+number+". Indexed publication year: "+year+". Abstract only. "+trim(summary,5000)));
        }
        return result;
    }
    Object perform(String id,String op,JSONObject a)throws Exception {
        try {
            switch(op){
                case "chat":return chat(id,a);
                case "image":return Artwork.fetch(this,id,a);
                case "search":return search(id,a);
                case "patents":return patents(id,a.getString("query"));
                case "page":return readPage(id,a.getString("url"),a.optInt("timeout",24000));
                default:throw new IOException("Action unavailable.");
            }
        } finally {stop(id);}
    }
}
