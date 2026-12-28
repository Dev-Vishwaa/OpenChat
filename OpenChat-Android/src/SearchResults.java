package app.openchat.mobile;

import org.json.*;
import org.jsoup.Jsoup;
import org.jsoup.nodes.*;
import org.jsoup.parser.Parser;
import java.io.IOException;
import java.net.URI;
import java.net.URLDecoder;
import java.util.LinkedHashMap;
import java.util.Locale;

/** Parse public result pages only. Do not use navigation, ads or verification pages as evidence. */
final class SearchResults {
    private final LinkedHashMap<String,JSONObject> rows=new LinkedHashMap<>();
    private final String provider;
    private final int limit;
    SearchResults(String name,int max){provider=name;limit=max;}
    JSONArray rows(){return new JSONArray(rows.values());}

    static String target(String link){
        try{
            if(link.startsWith("//"))link="https:"+link;
            URI u=new URI(link);
            String h=u.getHost()==null?"":u.getHost().toLowerCase(Locale.ROOT);
            boolean google=h.equals("www.google.com")||h.equals("google.com");
            boolean duck=h.equals("duckduckgo.com")||h.endsWith(".duckduckgo.com");
            if((google&&"/url".equals(u.getPath())||duck&&u.getPath().startsWith("/l/"))&&u.getRawQuery()!=null){
                for(String pair:u.getRawQuery().split("&")){
                    int n=pair.indexOf('=');
                    if(n<1)continue;
                    String key=pair.substring(0,n);
                    if(duck?"uddg".equals(key):"url".equals(key)||"q".equals(key)){
                        String value=URLDecoder.decode(pair.substring(n+1),"UTF-8");
                        if(value.startsWith("https://")||value.startsWith("http://")){u=new URI(value);break;}
                    }
                }
            }
            if(u.getHost()==null||u.getUserInfo()!=null||u.getPort()!=-1&&u.getPort()!=443)return "";
            h=u.getHost().toLowerCase(Locale.ROOT);
            if(h.equals("duckduckgo.com")||h.endsWith(".duckduckgo.com")||
               h.equals("www.google.com")||h.equals("google.com")||h.equals("accounts.google.com")||
               h.equals("consent.google.com")||h.endsWith("googleadservices.com")||h.endsWith("doubleclick.net")||
               h.equals("localhost")||!h.contains(".")||h.matches("[0-9.]+"))return "";
            if(!"https".equalsIgnoreCase(u.getScheme())&&!"http".equalsIgnoreCase(u.getScheme()))return "";
            String s=u.normalize().toASCIIString().split("#",2)[0].replaceFirst("^http://","https://");
            return s.length()>2048?"":s;
        }catch(Exception invalid){return "";}
    }
    void add(String url,String title,String snippet)throws JSONException{
        if(rows.size()>=limit)return;
        String s=target(url);
        if(s.isEmpty()||title.trim().isEmpty())return;
        String k=s.replaceFirst("/$","");
        if(!rows.containsKey(k))rows.put(k,new JSONObject().put("url",s).put("title",Network.trim(title.trim(),220))
             .put("snippet",Network.trim(snippet.trim(),650)).put("provider",provider));
    }
    static boolean blocked(Document doc){
        return doc.selectFirst("form#challenge-form, form#img-form, .anomaly-modal__modal, #captcha-form, form[action*='/sorry/'], #challenge-running")!=null;
    }
    static JSONArray html(Document doc,String engine,int max)throws Exception{
        if(blocked(doc))throw new IOException("The search engine requires verification.");
        SearchResults out=new SearchResults(engine,max);
        if("Brave web".equals(engine)){
            for(Element row:doc.select(".snippet[data-type=web]")){
                Element title=row.selectFirst(".search-snippet-title,.title");
                Element link=title==null?null:title.closest("a[href]");
                if(link==null)continue;
                Element snippet=row.selectFirst(".generic-snippet .content,.snippet-description");
                String url=link.absUrl("href");
                if(url.startsWith("https://search.brave.com/")&&!url.startsWith("https://search.brave.com/go/"))continue;
                out.add(url,title.text(),snippet==null?"":snippet.text());
                if(out.rows.size()>=max)break;
            }
            return out.rows();
        }
        boolean google=engine.equals("Google");
        doc.select(".result--ad, .result-link--ad, #tads, #bottomads, [data-text-ad], [data-ta-slot]").remove();
        for(Element el:doc.select(google?"a[href] h3, a[href] .vvjwJb, h3 a[href]":"a.result__a[href], a.result-link[href]")){
            Element link=el.closest("a[href]");
            if(link==null)continue;
            Element summary=null;
            if(google){
                Element box=link.closest(".MjjYud,.tF2Cxc,.Gx5Zad,.g,[data-snhf]");
                if(box!=null)summary=box.selectFirst(".VwiC3b,.s3v9rd,.BNeawe.s3v9rd,[data-sncf]");
            }else if(el.hasClass("result-link")){
                Element row=link.closest("tr");
                if(row!=null&&row.nextElementSibling()!=null)summary=row.nextElementSibling().selectFirst(".result-snippet");
            }else{
                Element box=link.closest(".result");
                if(box!=null)summary=box.selectFirst(".result__snippet");
            }
            out.add(link.absUrl("href"),el.text(),summary==null?"":summary.text());
            if(out.rows.size()>=max)break;
        }
        return out.rows();
    }

    static JSONArray index(String name,String body,int max)throws JSONException,IOException{
        SearchResults out=new SearchResults(name,max);
        if("Bing RSS".equals(name)){
            for(Element item:Jsoup.parse(body,"",Parser.xmlParser()).select("channel > item")){
                String href=item.select("link").text();
                if(href.startsWith("https://www.bing.com/")||href.startsWith("https://bing.com/"))continue;
                out.add(href,item.select("title").text(),Jsoup.parse(item.select("description").text()).text());
            }
            return out.rows();
        }
        if("arXiv".equals(name)){
            for(Element e:Jsoup.parse(body,"",Parser.xmlParser()).select("entry")){
                out.add(e.select("id").text(),e.select("title").text(),e.select("summary").text());
            }
            return out.rows();
        }
        JSONObject d=new JSONObject(body);
        if("Wikipedia".equals(name)){
            JSONArray pages=d.getJSONArray("pages");
            for(int i=0;i<pages.length();i++){
                JSONObject page=pages.getJSONObject(i);
                String key=page.optString("key");
                if(key.isEmpty()||key.contains(":"))continue;
                out.add("https://en.wikipedia.org/wiki/"+java.net.URLEncoder.encode(key,"UTF-8").replace("+","%20"),
                   page.optString("title"),Jsoup.parse(page.optString("excerpt")).text());
            }
            return out.rows();
        }
        if("Google Patents".equals(name)){
            JSONArray clusters=d.getJSONObject("results").getJSONArray("cluster");
            for(int j=0;j<clusters.length()&&out.rows.size()<max;j++){
                JSONArray group=clusters.getJSONObject(j).optJSONArray("result");
                if(group==null)continue;
                for(int i=0;i<group.length()&&out.rows.size()<max;i++){
                    JSONObject p=group.getJSONObject(i).optJSONObject("patent");
                    if(p==null)continue;
                    String n=p.optString("publication_number");
                    if(n.matches("[a-zA-Z0-9.-]+"))out.add("https://patents.google.com/patent/"+n,
                        n+" · "+Jsoup.parse(p.optString("title")).text(),Jsoup.parse(p.optString("snippet")).text());
                }
            }
            return out.rows();
        }
        JSONArray list=name.equals("Crossref")?d.getJSONObject("message").getJSONArray("items"):
            d.getJSONArray(name.equals("Semantic Scholar")?"data":"results");
        for(int i=0;i<list.length()&&out.rows.size()<max;i++){
            JSONObject r=list.optJSONObject(i);if(r==null)continue;
            if(name.equals("Crossref")){
                if(r.optJSONArray("title")!=null)out.add(r.optString("URL"),r.getJSONArray("title").optString(0),"");
            }else{
                JSONObject loc=r.optJSONObject("primary_location");
                String url=loc==null?r.optString("url"):loc.optString("landing_page_url");
                if(target(url).isEmpty())url=r.optString("doi",r.optString("id"));
                out.add(url,r.optString("title"),"");
            }
        }
        return out.rows();
    }
}
