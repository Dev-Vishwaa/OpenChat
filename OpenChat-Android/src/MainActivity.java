package app.openchat.mobile;

import android.app.Activity;
import android.content.*;
import android.database.Cursor;
import android.graphics.Color;
import android.net.Uri;
import android.os.*;
import android.provider.OpenableColumns;
import android.speech.RecognizerIntent;
import android.speech.tts.TextToSpeech;
import android.view.*;
import android.webkit.*;
import android.widget.*;
import java.io.*;
import java.util.*;
import java.util.concurrent.*;
import org.json.*;

public final class MainActivity extends Activity {
    static final String HOME="https://openchat.invalid/";
    FrameLayout root;
    WebView ui, panel;
    LinearLayout shelf;
    Store store;
    Network network;
    ExecutorService db=Executors.newSingleThreadExecutor(), io=Executors.newFixedThreadPool(5);
    Map<String,WebView> checks=new HashMap<>();
    TextToSpeech voice;
    String ticket, toSave, pendingSpeech;
    boolean speakingReady;

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        store=new Store(getApplicationContext());
        network=new Network(store,(id,text)->emit(id,"token",text));
        root=new FrameLayout(this);
        root.setBackgroundColor(Color.rgb(24,24,24));
        if(Build.VERSION.SDK_INT>=29)getWindow().setNavigationBarContrastEnforced(false);
        if(Build.VERSION.SDK_INT>=30){
            getWindow().setDecorFitsSystemWindows(false);
            root.setOnApplyWindowInsetsListener((view,i)->{
                android.graphics.Insets pads=i.getInsets(WindowInsets.Type.systemBars()|WindowInsets.Type.displayCutout()|WindowInsets.Type.ime());
                view.setPadding(pads.left,pads.top,pads.right,pads.bottom);return i;
            });
        }
        setContentView(root);
        if(Build.VERSION.SDK_INT>=33)getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
            android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT,this::handleBack);
        ui=web();
        ui.setBackgroundColor(Color.rgb(24,24,24));
        ui.setWebViewClient(new Local());
        ui.addJavascriptInterface(new Bridge(),"Mobile");
        root.addView(ui);
        ui.loadUrl(HOME+"index.html");
    }
    WebView web(){
        WebView w=new WebView(this);
        WebSettings s=w.getSettings();
        s.setJavaScriptEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setGeolocationEnabled(false);
        s.setMediaPlaybackRequiresUserGesture(true);
        s.setDomStorageEnabled(true);
        s.setSaveFormData(false);
        return w;
    }
    static WebResourceResponse block(){
        return new WebResourceResponse("text/plain","UTF-8",403,"Forbidden",Collections.emptyMap(),new ByteArrayInputStream(new byte[0]));
    }
    class Local extends WebViewClient {
        @Override public boolean shouldOverrideUrlLoading(WebView w,WebResourceRequest r){return true;}
        @Override public WebResourceResponse shouldInterceptRequest(WebView w,WebResourceRequest r){
            Uri uri=r.getUrl();
            if(!uri.toString().startsWith(HOME))return block();
            String path=uri.getPath().substring(1);
            if(path.contains("..")||!path.matches("[a-zA-Z0-9_./-]+"))return block();
            String ext=path.substring(path.lastIndexOf('.')+1);
            String type=MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext);
            if(ext.equals("js")||ext.equals("mjs"))type="application/javascript";
            if(ext.equals("wasm"))type="application/wasm";
            if(ext.equals("css"))type="text/css";
            if(ext.equals("svg"))type="image/svg+xml";
            if(type==null)type="application/octet-stream";
            try{
                if(path.equals("runner.js")||path.equals("python-worker.js")){
                    List<InputStream> scripts=new ArrayList<>();
                    if(path.startsWith("python-")){
                        for(String file:new String[]{"pyodide.js","pyodide.asm.js"}){
                            scripts.add(getAssets().open("vendor/python/"+file));
                            scripts.add(new ByteArrayInputStream(new byte[]{10,59,10}));
                        }
                    }
                    scripts.add(getAssets().open("runner.js"));
                    WebResourceResponse response=new WebResourceResponse(type,"UTF-8",new SequenceInputStream(Collections.enumeration(scripts)));
                    response.setResponseHeaders(Collections.singletonMap("Content-Security-Policy","default-src 'none'; script-src 'unsafe-eval' 'wasm-unsafe-eval'; worker-src 'none'; connect-src 'none'"));
                    return response;
                }
                return new WebResourceResponse(type,null,getAssets().open(path));
            }
            catch(Exception e){return block();}
        }
    }
    static String js(String value){return JSONObject.quote(value).replace("\u2028","\\u2028").replace("\u2029","\\u2029");}
    void emit(String id,String method,Object data){
        if(data==null)data=JSONObject.NULL;
        String literal=data instanceof String?js((String)data):data.toString().replace("\u2028","\\u2028").replace("\u2029","\\u2029");
        runOnUiThread(()->{if(ui!=null)ui.evaluateJavascript("window.receive("+js(id)+","+js(method)+","+literal+")",null);});
    }
    void fail(String id,Exception ex){
        String reason=ex instanceof IOException?ex.getMessage():null;
        if(ex instanceof java.net.SocketTimeoutException)reason="The connection timed out. Check your network and retry.";
        else if(ex instanceof java.net.UnknownHostException)reason="Service unavailable. Check your internet connection.";
        else if(ex instanceof ActivityNotFoundException)reason="Android has no app for this action.";
        if(reason==null||reason.length()>256)reason="Could not complete the action. Check your input and retry.";
        emit(id,"err",reason);
    }
    final class Bridge {
        @JavascriptInterface public double elapsedMs(){return SystemClock.elapsedRealtime();}
        @JavascriptInterface public boolean prefersLight(){
            return (getResources().getConfiguration().uiMode & android.content.res.Configuration.UI_MODE_NIGHT_MASK)
                ==android.content.res.Configuration.UI_MODE_NIGHT_NO;
        }
        @JavascriptInterface public void surface(String theme){
            final boolean light="light".equals(theme);
            final int color=Color.parseColor(light?"#FFFFFF":"blue-pink".equals(theme)?"#0A0B24":
                    "blue-turquoise".equals(theme)?"#051124":"orange-amber".equals(theme)?"#160D0A":"#191919");
            runOnUiThread(()->{
                if(ui==null)return;
                root.setBackgroundColor(color);
                ui.setBackgroundColor(color);
                if(Build.VERSION.SDK_INT>=30){
                    WindowInsetsController bars=getWindow().getInsetsController();
                    int mask=WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS|WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                    if(bars!=null)bars.setSystemBarsAppearance(light?mask:0,mask);
                }else{
                    getWindow().setStatusBarColor(color);
                    getWindow().setNavigationBarColor(color);
                    View decor=getWindow().getDecorView();
                    int flags=View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR|View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
                    decor.setSystemUiVisibility((decor.getSystemUiVisibility() & ~flags)|(light?flags:0));
                }
            });
        }
        @JavascriptInterface public void request(String id,String op,String body){
            if(!id.matches("[0-9]+"))return;
            ExecutorService worker=Arrays.asList("put","get","remove","key","keys").contains(op)?db:io;
            worker.execute(()->{
                try{
                    JSONObject a=new JSONObject(body);
                    Object result=true;
                    switch(op){
                        case "get": result=store.get(a.getString("key"));break;
                        case "put": store.put(a.getString("key"),a.getString("value"));break;
                        case "remove": store.remove(a.getString("key"));break;
                        case "key": store.saveKey(a.getString("name"),a.getString("value"));break;
                        case "keys": result=store.configured();break;
                        case "pdf":result=Store.b64(Report.render(a.getJSONObject("doc"),a.getJSONObject("theme"),a.optJSONObject("pictures")));break;
                        case "saveFile":result=store.write(a.getString("name"),Store.bytes(a.getString("data")));break;
                        case "readFile": result=Store.b64(store.readFile(a.getString("id")));break;
                        case "deleteFile":result=store.file(a.getString("id")).delete();break;
                        case "chat":case "image":case "search":case "patents":case "page":result=network.perform(id,op,a);break;
                        case "stop":network.stopAll();runOnUiThread(()->{
                            for(String k:new ArrayList<>(checks.keySet()))finishCheck(k,"err","Stopped");
                            if(voice!=null)voice.stop();
                        });break;
                        default:runOnUiThread(()->action(id,op,a));return;
                    }
                    emit(id,"ok",result);
                }catch(Exception e){fail(id,e);}
            });
        }
    }
    void action(String id,String op,JSONObject a){
        try{
            if(ui==null)return;
            Intent intent;
            switch(op){
                case "copy":
                    ((ClipboardManager)getSystemService(CLIPBOARD_SERVICE)).setPrimaryClip(ClipData.newPlainText("OpenChat",a.getString("text")));break;
                case "select":case "download":case "listen":
                    if(ticket!=null)throw new IOException("Complete the open Android dialog first.");
                    int code;
                    if(op.equals("listen")){
                        code=3;
                        intent=new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                          .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL,RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                          .putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE,true);
                    }else{
                        code=op.equals("select")?1:2;
                        intent=new Intent(code==1?Intent.ACTION_OPEN_DOCUMENT:Intent.ACTION_CREATE_DOCUMENT)
                             .addCategory(Intent.CATEGORY_OPENABLE).setType(a.optString("mime","*/*"));
                        if(code==2){
                            toSave=a.getString("id");
                            intent.putExtra(Intent.EXTRA_TITLE,a.getString("name"));
                        }
                    }
                    startActivityForResult(intent,code);ticket=id;return;
                case "speak":
                    pendingSpeech=a.optString("text");
                    if(voice==null){
                        voice=new TextToSpeech(this,status->runOnUiThread(()->{
                            speakingReady=status==TextToSpeech.SUCCESS;
                            if(speakingReady)speak();else Toast.makeText(this,"Install a text-to-speech engine in Android settings.",Toast.LENGTH_LONG).show();
                        }));
                    }else if(speakingReady)speak();
                    break;
                case "external":case "browse":
                    Uri link=Uri.parse(a.getString("url"));
                    if(!"https".equals(link.getScheme())||link.getHost()==null)throw new IOException("Use an HTTPS link.");
                    if(op.equals("browse"))openPanel(link.toString(),null);
                    else startActivity(new Intent(Intent.ACTION_VIEW,link).setPackage("com.brave.browser"));
                    break;
                case "preview":openPanel(null,a.getString("html"));break;
                case "review":review(id,a);return;
                case "exit":moveTaskToBack(true);break;
                default:throw new IOException("Action unavailable.");
            }
            emit(id,"ok",true);
        }catch(Exception e){fail(id,e);}
    }
    void speak(){
        voice.stop();
        if(pendingSpeech.isEmpty())return;
        for(int n=0;n<pendingSpeech.length();n+=3000)
            voice.speak(pendingSpeech.substring(n,Math.min(n+3000,pendingSpeech.length())),TextToSpeech.QUEUE_ADD,null,"reply"+n);
    }
    @Override protected void onActivityResult(int code,int status,Intent intent){
        super.onActivityResult(code,status,intent);
        String id=ticket, file=toSave;ticket=null;toSave=null;
        if(id==null)return;
        if(status!=RESULT_OK||intent==null){emit(id,"err","Cancelled");return;}
        if(code==3){
            ArrayList<String> words=intent.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS);
            if(words==null||words.size()==0)emit(id,"err","No speech detected.");
            else emit(id,"ok",words.get(0));
            return;
        }
        Uri uri=intent.getData();
        io.execute(()->{
            try{
                ContentResolver cr=getContentResolver();
                if(uri==null||!"content".equals(uri.getScheme()))throw new IOException("Select a file in Android Files.");
                if(code==1){
                    String name="document";
                    try(Cursor c=cr.query(uri,new String[]{OpenableColumns.DISPLAY_NAME},null,null,null)){
                        if(c!=null&&c.moveToFirst()&&!c.isNull(0))name=c.getString(0);
                    }
                    emit(id,"ok",store.write(name,Store.read(cr.openInputStream(uri),24*1024*1024)));
                }else{
                    try(OutputStream stream=cr.openOutputStream(uri,"wt")){stream.write(store.readFile(file));}
                    emit(id,"ok",true);
                }
            }catch(Exception e){fail(id,e);}
        });
    }

    int dp(int value){return Math.round(value*getResources().getDisplayMetrics().density);}
    Button button(String label, View.OnClickListener handler){
        Button b=new Button(this);
        b.setText(label);b.setTextSize(14);b.setAllCaps(false);b.setOnClickListener(handler);
        b.setBackgroundColor(Color.TRANSPARENT);b.setMinWidth(0);b.setMinimumWidth(0);b.setPadding(dp(12),0,dp(12),0);
        shelf.addView(b,-2,dp(48));return b;
    }
    void closePanel(){
        if(panel==null)return;
        WebView old=panel;panel=null;
        root.removeView(shelf);shelf.removeAllViews();old.stopLoading();old.destroy();shelf=null;
        ui.setLayoutParams(new FrameLayout.LayoutParams(-1,-1));
    }
    void openPanel(String url,String html){
        closePanel();
        shelf=new LinearLayout(this);
        shelf.setOrientation(LinearLayout.VERTICAL);
        shelf.setBackgroundColor(Color.rgb(32,32,32));
        LinearLayout bar=new LinearLayout(this);
        LinearLayout body=shelf;shelf=bar;
        panel=web();
        final WebView w=panel;
        button("‹ Back",v->{if(w.canGoBack())w.goBack();else closePanel();});
        TextView title=new TextView(this);title.setSingleLine(true);title.setTextSize(13);
        title.setEllipsize(android.text.TextUtils.TruncateAt.END);title.setText("Preview");
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.addView(title,new LinearLayout.LayoutParams(0,-2,1));
        if(url!=null){
            button("Ask",v->{
                String page=w.getUrl();
                if(page!=null&&page.startsWith("https://")){
                    closePanel();
                    ui.evaluateJavascript("window.attachLink("+js(page)+")",null);
                }
            });
            button("Brave",v->{try{startActivity(new Intent(Intent.ACTION_VIEW,Uri.parse(w.getUrl())).setPackage("com.brave.browser"));}
                catch(Exception e){Toast.makeText(this,"Install Brave to open externally.",Toast.LENGTH_SHORT).show();}});
            w.setWebViewClient(new WebViewClient(){
                @Override public boolean shouldOverrideUrlLoading(WebView w,WebResourceRequest r){
                    return !"https".equals(r.getUrl().getScheme())||"openchat.invalid".equals(r.getUrl().getHost());
                }
                @Override public void onPageStarted(WebView view,String u,android.graphics.Bitmap icon){title.setText(Uri.parse(u).getHost());}
            });
            w.getSettings().setBuiltInZoomControls(true);w.getSettings().setDisplayZoomControls(false);
            w.getSettings().setUseWideViewPort(true);w.getSettings().setLoadWithOverviewMode(true);
            w.loadUrl(url);
        }else sandbox(w,html,null);
        button("↻",v->w.reload());
        button("Close",v->closePanel());
        shelf=body;shelf.addView(bar,-1,dp(48));shelf.addView(w,-1,-1);
        int size=root.getWidth();
        if(size>dp(820)){
            ui.setLayoutParams(new FrameLayout.LayoutParams(size/2,-1));
            root.addView(shelf,new FrameLayout.LayoutParams(size-size/2,-1,Gravity.END));
        }else root.addView(shelf);
    }
    void sandbox(WebView w,String html,Runnable ready){
        String origin="https://"+UUID.randomUUID()+".invalid/index.html";
        String csp="<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval' blob:; style-src 'unsafe-inline'; font-src data:; img-src data: blob:; media-src blob: data:; worker-src blob:; form-action 'none'; base-uri 'none'\">";
        String hook=ready==null?"":"<script>window.__issues=[];addEventListener('error',e=>__issues.push(e.message||'Resource failed'));addEventListener('unhandledrejection',e=>__issues.push(String(e.reason)))</script>";
        String document="<!doctype html>"+csp+hook+html.replaceFirst("(?i)<!doctype html>","");
        byte[] source=document.getBytes(java.nio.charset.StandardCharsets.UTF_8);
        w.setWebViewClient(new Local(){
            @Override public WebResourceResponse shouldInterceptRequest(WebView view,WebResourceRequest req){
                if(req.isForMainFrame()&&origin.equals(req.getUrl().toString()))
                    return new WebResourceResponse("text/html","UTF-8",new ByteArrayInputStream(source));
                return block();
            }
            @Override public void onPageFinished(WebView v,String u){if(ready!=null&&origin.equals(u))v.postDelayed(ready,480);}
        });
        w.loadUrl(origin);
    }
    void review(String id,JSONObject a)throws Exception{
        String html=a.getString("html");
        int width=Math.min(1280,Math.max(320,a.getInt("width")));
        String source="window.__qaAdjacent="+a.optBoolean("adjacent",false)+";window.__qaCorners="+a.optBoolean("corners",false)+";window.__qaKeys="+a.optBoolean("numberKeys",false)+";window.__qaNoScroll="+a.optBoolean("noScroll",false)+";"+
            new String(Store.read(getAssets().open("review.js"),64000),"UTF-8");
        WebView w=web();checks.put(id,w);
        w.setInitialScale(100);w.setFocusable(false);
        w.setAlpha(0.01f);w.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        root.addView(w,0,new FrameLayout.LayoutParams(width,844));
        sandbox(w,html,()->{
            if(checks.get(id)!=w)return;
            w.evaluateJavascript(source,r->checkPoll(id,w));
        });
        root.postDelayed(()->finishCheck(id,"err","The interactive check timed out."),12000);
    }
    void checkPoll(String id,WebView w){
        if(checks.get(id)!=w)return;
        w.evaluateJavascript("window.__ocResult || null",r->{
            if(r==null||r.equals("null"))root.postDelayed(()->checkPoll(id,w),120);
            else try{finishCheck(id,"ok",new JSONObject(r));}catch(Exception e){finishCheck(id,"err","Invalid check result.");}
        });
    }
    void finishCheck(String id,String method,Object data){
        WebView w=checks.remove(id);if(w==null)return;
        root.removeView(w);w.stopLoading();w.destroy();emit(id,method,data);
    }
    @Override public void onBackPressed(){handleBack();}
    @Override public void onConfigurationChanged(android.content.res.Configuration config){
        super.onConfigurationChanged(config);
        if(ui!=null)ui.evaluateJavascript("if(typeof Appearance!=='undefined') Appearance.apply()",null);
    }
    void handleBack(){
        if(panel!=null){if(panel.canGoBack())panel.goBack();else closePanel();}
        else ui.evaluateJavascript("window.back && window.back()",null);
    }
    @Override protected void onPause(){
        if(ui!=null)ui.evaluateJavascript("if(typeof ActivityLog!=='undefined') ActivityLog.pause()",null);
        if(voice!=null)voice.stop();
        super.onPause();
    }
    @Override protected void onResume(){
        super.onResume();
        if(ui!=null)ui.evaluateJavascript("if(typeof ActivityLog!=='undefined') ActivityLog.resume()",null);
    }
    @Override protected void onDestroy(){
        closePanel();
        for(String id:new ArrayList<>(checks.keySet()))finishCheck(id,"err","Stopped");
        if(voice!=null)voice.shutdown();
        if(ui!=null){root.removeView(ui);ui.destroy();ui=null;}
        io.shutdownNow();db.execute(()->store.close());db.shutdown();
        new Thread(network::stopAll).start();
        super.onDestroy();
    }
}
