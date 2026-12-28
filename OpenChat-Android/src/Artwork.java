package app.openchat.mobile;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import javax.net.ssl.HttpsURLConnection;
import org.json.*;

/** Public, fixed origin by default. Chat keys are never attached to image URLs. */
final class Artwork {
    private static final String PUBLIC = "https://image.pollinations.ai/prompt/";
    private static final String WORKERS = "https://api.cloudflare.com/client/v4/accounts/";
    static JSONObject decode(byte[] raw)throws IOException,JSONException{
        BitmapFactory.Options opts=new BitmapFactory.Options();
        opts.inJustDecodeBounds=true;
        BitmapFactory.decodeByteArray(raw,0,raw.length,opts);
        int w=opts.outWidth,h=opts.outHeight;
        if(w<128 || w>2048 || h<128 || h>2048 || Math.abs(w-h)>w*.1 ||
                !Arrays.asList("image/jpeg","image/png","image/webp").contains(opts.outMimeType))
            throw new IOException("Image response was invalid.");
        Bitmap bitmap=BitmapFactory.decodeByteArray(raw,0,raw.length);
        if(bitmap==null)throw new IOException("The illustration was incomplete.");
        try(ByteArrayOutputStream image=new ByteArrayOutputStream()){
            if(!bitmap.compress(Bitmap.CompressFormat.JPEG,95,image))throw new IOException("Image conversion failed.");
            return new JSONObject().put("data",Store.b64(image.toByteArray())).put("width",w).put("height",h);
        }finally{bitmap.recycle();}
    }
    static JSONObject problem(int status,String retry)throws JSONException{
        int delay=retry!=null && retry.matches("[0-9]{1,5}")?Math.max(1,Integer.parseInt(retry)):0;
        boolean limited=status==429 || (status==402 && delay>0);
        boolean transientIssue=Arrays.asList(408,500,502,503,504,520,522,524).contains(status);
        return new JSONObject().put("error",limited?"Image service rate limited.":"Image service returned HTTP "+status+".")
            .put("retry",delay<=90 && (transientIssue||limited&&delay>0)).put("wait",delay).put("limited",limited);
    }
    static JSONObject fetch(Network net,String id,JSONObject args)throws Exception{
        String description=args.getString("prompt").trim();
        if(description.isEmpty()||description.length()>3500)throw new IOException("Use a short image description.");
        String provider=args.optString("provider","Pollinations");
        try{
            if("NVIDIA".equals(provider))return net.nvidiaImage(id,args);
            boolean cloud="Cloudflare".equals(provider);
            HttpsURLConnection c;
            if(cloud){
                String account=net.store.key("account","");
                if(!account.matches("[0-9a-fA-F]{32}"))throw new IOException("Check the Workers AI account ID.");
                String model=args.optString("model","klein-4b");
                String path;
                switch(model){
                    case "lucid":path="@cf/leonardo/lucid-origin";break;
                    case "dev":case "klein-9b":case "klein-4b":path="@cf/black-forest-labs/flux-2-"+model;break;
                    default:throw new IOException("Invalid image model.");
                }
                String token=net.store.key("cloudflare","");
                c=net.open(id,new URL(WORKERS+account+"/ai/run/"+path),140000);
                c.setRequestMethod("POST");c.setDoOutput(true);
                c.setRequestProperty("Authorization","Bearer "+token);
                c.setRequestProperty("Accept","application/json");
                JSONObject fields=new JSONObject().put("prompt",description).put("width",1024).put("height",1024);
                if("dev".equals(model)||"lucid".equals(model))fields.put("steps",25);
                String body;
                if("lucid".equals(model)){
                    c.setRequestProperty("Content-Type","application/json");
                    body=fields.toString();
                }else{
                    String boundary="oc"+UUID.randomUUID();
                    c.setRequestProperty("Content-Type","multipart/form-data; boundary="+boundary);
                    StringBuilder data=new StringBuilder();
                    for(Iterator<String> it=fields.keys();it.hasNext();){
                        String name=it.next();
                        data.append("--").append(boundary).append("\r\nContent-Disposition: form-data; name=\"")
                            .append(name).append("\"\r\n\r\n").append(fields.get(name)).append("\r\n");
                    }
                    body=data.append("--").append(boundary).append("--\r\n").toString();
                }
                byte[] bytes=body.getBytes(StandardCharsets.UTF_8);
                c.setFixedLengthStreamingMode(bytes.length);
                try(OutputStream out=c.getOutputStream()){out.write(bytes);}
            }else{
                if(!"Pollinations".equals(provider))throw new IOException("Unknown image provider.");
                String text=URLEncoder.encode(description,"UTF-8").replace("+","%20");
                if(text.equals(".")||text.equals("..")||text.length()>6000)throw new IOException("Shorten the image description.");
                c=net.open(id,new URL(PUBLIC+text+"?width=768&height=768&seed="+new Random().nextInt(Integer.MAX_VALUE)+"&private=true&safe=true"),90000);
                c.setRequestProperty("Accept","image/*");
            }
            int code=c.getResponseCode();
            // A cooldown can arrive as a well-formed JPEG with an error status.
            if(code!=200)return problem(code,c.getHeaderField("Retry-After"));
            String mime=c.getContentType();
            if(mime==null)throw new IOException("No image data.");
            byte[] raw=Store.read(c.getInputStream(),12<<20);
            if(cloud && mime.contains("json")){
                JSONObject result=new JSONObject(new String(raw,StandardCharsets.UTF_8));
                if(!result.optBoolean("success")||result.optJSONObject("result")==null)
                    throw new IOException("Cloudflare did not return an image.");
                raw=Store.bytes(result.getJSONObject("result").getString("image"));
            }else if(!mime.startsWith("image/"))throw new IOException("No image data.");
            return decode(raw);
        }catch(SocketTimeoutException|SocketException|UnknownHostException e){
            return new JSONObject().put("error","Image service unavailable.").put("retry",true);
        }catch(Exception e){
            // Even a network exception can contain a private URL.
            throw new IOException("The image service could not return a valid picture. Check your provider settings.");
        }
    }
}
