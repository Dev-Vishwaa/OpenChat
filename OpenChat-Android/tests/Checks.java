package app.openchat.mobile;

import android.app.*;
import android.os.*;
import android.content.Intent;
import android.webkit.WebView;
import android.view.*;
import java.io.*;
import java.util.concurrent.*;
import org.json.*;

public final class Checks extends Instrumentation {
    WebView web;
    String pipe,bot;
    boolean publicSearch,publicWeb,seed,publicArt;
    WebView find(View view){
        if(view instanceof WebView)return (WebView)view;
        if(view instanceof ViewGroup){
            ViewGroup group=(ViewGroup)view;
            for(int i=0;i<group.getChildCount();i++){
                WebView w=find(group.getChildAt(i));if(w!=null)return w;
            }
        }
        return null;
    }
    String js(String src)throws Exception{
        ArrayBlockingQueue<String> slot=new ArrayBlockingQueue<>(1);
        runOnMainSync(()->web.evaluateJavascript(src,r->slot.offer(r==null?"null":r)));
        String answer=slot.poll(8,TimeUnit.SECONDS);
        if(answer==null)throw new Exception("WebView unresponsive");
        return answer;
    }
    public void onCreate(Bundle args){super.onCreate(args);if(args!=null){publicArt="yes".equals(args.getString("publicArt"));pipe=args.getString("livePipe");bot=args.getString("bot");seed="yes".equals(args.getString("upgradeSeed"));publicSearch="yes".equals(args.getString("publicSearch"));publicWeb="yes".equals(args.getString("publicWeb"));}start();}
    private void checkSearchParsers() throws Exception {
        String google="<div class=g><a href='/url?q=https%3A%2F%2Fexample.org%2Farticle'><h3>Report</h3></a><span class=VwiC3b>Detail</span></div>"+
          "<div id=tads><a href='https://ads.example.org'><h3>Ad</h3></a></div><a href='https://example.org/article#dup'><h3>Duplicate</h3></a>";
        JSONArray g=SearchResults.html(org.jsoup.Jsoup.parse(google,"https://www.google.com/search"),"Google",7);
        if(g.length()!=1||!g.getJSONObject(0).getString("url").equals("https://example.org/article")||!g.getJSONObject(0).getString("snippet").equals("Detail"))throw new Exception("Google results");
        String ddg="<div class=result><a class=result__a href='//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fresearch'>Title</a><div class=result__snippet>Details</div></div>"+
            "<div class=result--ad><a class=result__a href='https://ads.example.org'>Ad</a></div>";
        JSONArray d=SearchResults.html(org.jsoup.Jsoup.parse(ddg,"https://html.duckduckgo.com/html/"),"DuckDuckGo",7);
        if(d.length()!=1||!d.getJSONObject(0).getString("url").equals("https://example.com/research"))throw new Exception("DuckDuckGo results");
        String lite="<table><tr><td><a href='https://example.org/page' class=result-link>Topic</a></td></tr><tr><td class=result-snippet>Description</td></tr></table>";
        if(!SearchResults.html(org.jsoup.Jsoup.parse(lite,"https://lite.duckduckgo.com/"),"DuckDuckGo Lite",5).getJSONObject(0).getString("snippet").equals("Description"))throw new Exception("Lite result");
        try{SearchResults.html(org.jsoup.Jsoup.parse("<form id=challenge-form></form>"),"DuckDuckGo",7);throw new Exception("Challenge was accepted");}catch(IOException expected){}
        String feed="<rss><channel><item><title>Sample</title><link>https://example.org/topic</link><description>A source</description></item></channel></rss>";
        if(!SearchResults.index("Bing RSS",feed,4).getJSONObject(0).getString("url").equals("https://example.org/topic"))throw new Exception("RSS results");
        if(!SearchResults.target("javascript:void(0)").isEmpty()||!SearchResults.target("https://user@example.org/foo").isEmpty())throw new Exception("Unexpected result address");
    }
    public void onStart(){
        Bundle result=new Bundle();
        try{
            if(!Build.HARDWARE.equals("ranchu"))throw new Exception("Test emulator required");
            String stream="data: {\"choices\":[{\"delta\":{\"content\":\"One\"}}]}\n\ndata: {\"choices\":[{\"delta\":{\"content\":\" two\"},\"finish_reason\":\"stop\"}]}\n\ndata: {\"choices\":[],\"usage\":{\"total_tokens\":17}}\n\ndata: [DONE]\n";
            StringBuilder output=new StringBuilder();
            JSONObject decoded=Network.decode(new ByteArrayInputStream(stream.getBytes("UTF-8")),"qa",(id,s)->output.append(s),()->true);
            if(!output.toString().equals("One two")||decoded.getInt("tokens")!=17)throw new Exception("SSE decode failure");
            try{
                Network.decode(new ByteArrayInputStream(stream.substring(0,stream.indexOf('\n')).getBytes("UTF-8")),"qa",(id,s)->{},()->true);
                throw new Exception("Incomplete stream accepted");
            }catch(IOException expected){}
            Intent it=getTargetContext().getPackageManager().getLaunchIntentForPackage("app.openchat.mobile");
            Activity a=startActivitySync(it.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            runOnMainSync(()->web=find(a.getWindow().getDecorView()));
            for(int i=0;i<70&&!js("!!document.querySelector('#bots button')").equals("true");i++)Thread.sleep(200);
            if(!js("!!document.querySelector('#bots button')").equals("true"))throw new Exception("Startup failed");
            if(seed||publicWeb){
                MainActivity main=(MainActivity)a;
                if(seed){
                    if(main.store.configured().length()!=0||!"true".equals(js("state.threads.length===0")))throw new IOException("Requires an empty QA installation.");
                    js("(async()=>{await openChat('scout');chat.turns.push({role:'user',text:'Upgrade check 417'});state.mode='Fast';await save();window.seeded=true})()");
                    for(int i=0;i<45&&!"true".equals(js("!!window.seeded"));i++)Thread.sleep(100);
                    if(!"true".equals(js("!!window.seeded")))throw new IOException("Seed failed");
                    main.store.saveKey("gemini.qa","test-only-placeholder");
                    result.putString("stream","PASS saved sample conversation, mode and test vault entry on previous release");
                }else{
                    boolean ok="true".equals(js("state.mode==='Fast'&&chat.bot==='scout'&&chat.turns.at(-1)?.text==='Upgrade check 417'&&document.querySelector('#messages').textContent.includes('Upgrade check 417')"));
                    if(!ok||!"test-only-placeholder".equals(main.store.key("gemini","qa")))throw new IOException("Upgrade check failed");
                    main.store.saveKey("gemini.qa","");
                    result.putString("stream","PASS upgrade preserved displayed bot chat, mode and encrypted test setting");
                }
                finish(Activity.RESULT_OK,result);return;
            }
            if(publicArt){
                MainActivity main=(MainActivity)a;
                if(main.store.configured().length()!=0)throw new IOException("Requires an empty vault.");
                js("(async()=>{await openChat();tool='image';document.querySelector('#prompt').value='A tiny green fishing boat below a lighthouse at sunset, watercolor on textured paper';await send();const t=chat.turns.at(-1);window.imageDone=t.files?.length===1&&!t.error?t.files[0].id:'failed'})()");
                for(int i=0;i<900&&!"true".equals(js("!!window.imageDone"));i++)Thread.sleep(500);
                String check=new JSONArray("["+js("window.imageDone||'timeout'")+"]").getString(0);
                if(!check.matches("[a-f0-9-]{36}"))throw new IOException("Image result: "+js("chat.turns.at(-1).error||'no image'"));
                byte[] b=main.store.readFile(check);
                android.graphics.BitmapFactory.Options opts=new android.graphics.BitmapFactory.Options();opts.inJustDecodeBounds=true;
                android.graphics.BitmapFactory.decodeByteArray(b,0,b.length,opts);
                if(opts.outWidth<512||opts.outWidth!=opts.outHeight||main.store.configured().length()!=0)throw new IOException("Image check failed");
                result.putString("stream","PASS standalone keyless image generation, empty vault, one "+opts.outWidth+" px image, "+b.length+" bytes");
                finish(Activity.RESULT_OK,result);return;
            }
            if(publicSearch){
                StringBuilder record=new StringBuilder();
                for(String query:new String[]{"lithium battery electrolyte","rechargeable lithium electrolyte","battery electrolyte additive"}){
                    JSONArray list=(JSONArray)((MainActivity)a).network.perform("qa-public","patents",new JSONObject().put("query",query));
                    record.append(query).append(" · ").append(list.length()).append(" records");
                    if(list.length()>0)record.append(" · ").append(list.getJSONObject(0).getString("title"));
                    record.append("\n");
                }
                result.putString("stream",record.toString());finish(Activity.RESULT_OK,result);return;
            }
            if(pipe!=null){
                Live.run(this,(MainActivity)a,pipe,bot);
                result.putString("stream","Android live task finished");
                finish(Activity.RESULT_OK,result);return;
            }
            checkSearchParsers();
            JSONObject cool=Artwork.problem(402,"38");
            if(!cool.getBoolean("retry")||cool.getInt("wait")!=38||Artwork.problem(402,"").getBoolean("retry")||
                Artwork.problem(429,"800").getBoolean("retry")||Artwork.problem(401,"").getBoolean("retry"))
                throw new IOException("Invalid image cooldown handling");
            ByteArrayOutputStream out=new ByteArrayOutputStream();
            try(InputStream f=getContext().getAssets().open("device.js")){
                byte[] b=new byte[4096];int n;
                while((n=f.read(b))>0)out.write(b,0,n);
            }
            js(out.toString("UTF-8"));
            for(int i=0;i<360;i++){

                Thread.sleep(450);
                if(js("!!window.qaDone").equals("true"))break;
            }
            result.putString("stream","PASS SSE stream, token count and interruption\nPASS Google, DuckDuckGo, Lite and RSS result parsing, challenge and ad filters\n"+js("window.qaReport||['Tests did not start']")+"\n"+js("window.qaDone||'timeout'"));
            finish(Activity.RESULT_OK,result);
        }catch(Exception ex){result.putString("stream",ex.toString());finish(Activity.RESULT_CANCELED,result);}
    }
}
