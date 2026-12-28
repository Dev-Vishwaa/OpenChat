package app.openchat.mobile;

import android.net.LocalServerSocket;
import android.net.LocalSocket;
import android.os.SystemClock;
import java.io.*;
import java.nio.charset.StandardCharsets;
import org.json.*;

/**
 * Only installed in the dedicated QA emulator. The user-supplied key reaches
 * the vault through an ephemeral adb socket and is removed on every exit.
 */
final class Live {
    static void send(DataOutputStream out,byte[] data)throws IOException{
        out.writeInt(data.length);out.write(data);out.flush();
    }
    static void run(Checks test,MainActivity app,String pipe,String bot)throws Exception{
        if(!pipe.matches("openchatqa[0-9a-f]{32}")||!bot.matches("scout|lead|artist|researcher|coder|search|deep|storybook"))
            throw new IllegalArgumentException("Invalid live test arguments");
        try(LocalServerSocket server=new LocalServerSocket(pipe);
                LocalSocket socket=server.accept()){
            socket.setSoTimeout(20000);
            DataOutputStream out=new DataOutputStream(socket.getOutputStream());
            DataInputStream in=new DataInputStream(socket.getInputStream());
            if(app.store.configured().length()!=0)throw new IllegalStateException("Only run on an empty QA installation.");
            send(out,("OpenChatQA:"+bot+":"+pipe).getBytes("UTF-8"));
            try{
                int size=in.readInt();if(size<16||size>512)throw new IOException("Key unavailable");
                byte[] b=new byte[size];in.readFully(b);
                app.store.saveKey("nvidia",new String(b,StandardCharsets.US_ASCII));
                java.util.Arrays.fill(b,(byte)0);
                String program;
                try(InputStream src=test.getContext().getAssets().open("live.js")){
                    program=new String(Store.read(src,64000),"UTF-8");
                }
                test.js("window.botUnderTest="+JSONObject.quote(bot)+";\n"+program);
                long end=SystemClock.elapsedRealtime()+1100000;
                String last="";
                while(SystemClock.elapsedRealtime()<end){
                    Thread.sleep(800);
                    String v=test.js("window.liveResult||null");
                    if(!v.equals("null")){
                        JSONObject result=new JSONObject(v);
                        String id=result.optString("fileId");
                        result.remove("fileId");
                        byte[] file=id.isEmpty()?new byte[0]:app.store.readFile(id);
                        result.put("type","complete");send(out,result.toString().getBytes("UTF-8"));
                        send(out,file);return;
                    }
                    String progress=test.js("window.liveStep||'Starting'");
                    if(!progress.equals(last)){
                        last=progress;
                        send(out,("{\"type\":\"progress\",\"name\":"+progress+"}").getBytes("UTF-8"));
                    }
                }
                throw new IOException("Task deadline reached");
            }finally{
                app.store.saveKey("nvidia","");
            }
        }
    }
}
