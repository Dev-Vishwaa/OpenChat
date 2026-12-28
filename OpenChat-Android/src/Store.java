package app.openchat.mobile;

import android.content.*;
import android.database.Cursor;
import android.database.sqlite.*;
import android.security.keystore.*;
import android.util.Base64;
import javax.crypto.*;
import javax.crypto.spec.GCMParameterSpec;
import java.security.KeyStore;
import java.nio.charset.StandardCharsets;
import java.io.*;
import java.util.UUID;
import org.json.*;

final class Store extends SQLiteOpenHelper {
    private final Context context;
    private final SharedPreferences keys;
    private static final String ALIAS="OpenChat.Mobile.Keys.v1";
    Store(Context c) {
        super(c,"openchat.db",null,1);
        context=c;
        keys=c.getSharedPreferences("provider-vault",Context.MODE_PRIVATE);
        setWriteAheadLoggingEnabled(true);
    }

    public void onCreate(SQLiteDatabase db) {
        db.execSQL("CREATE TABLE entries(k TEXT PRIMARY KEY,v TEXT NOT NULL)");
    }
    public void onUpgrade(SQLiteDatabase db,int oldVersion,int newVersion) {}
    synchronized void put(String key, String text) {
        ContentValues cv=new ContentValues();
        cv.put("k",key);
        cv.put("v",text);
        if(getWritableDatabase().insertWithOnConflict("entries",null,cv,SQLiteDatabase.CONFLICT_REPLACE)<0)
            throw new SQLiteException("Local storage is full.");
    }
    synchronized String get(String key) {
        // Read as byte chunks so long conversations also fit Android's CursorWindow.
        ByteArrayOutputStream data=new ByteArrayOutputStream();
        final int chunk=256*1024;
        for(;;){
            try(Cursor c=getReadableDatabase().rawQuery("SELECT substr(CAST(v AS BLOB),?,?) FROM entries WHERE k=?",
                    new String[]{String.valueOf(1+data.size()),String.valueOf(chunk),key})){
                if(!c.moveToFirst())return "";
                byte[] b=c.getBlob(0);
                if(b==null||b.length==0)break;
                data.write(b,0,b.length);
                if(b.length<chunk)break;
            }
        }
        return new String(data.toByteArray(),StandardCharsets.UTF_8);
    }
    synchronized void remove(String key) { getWritableDatabase().delete("entries","k=?",new String[]{key}); }
    private SecretKey master() throws Exception {
        KeyStore store=KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        if(store.containsAlias(ALIAS))return (SecretKey) store.getKey(ALIAS,null);
        KeyGenerator create=KeyGenerator.getInstance("AES","AndroidKeyStore");
        create.init(new KeyGenParameterSpec.Builder(ALIAS,KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256).build());
        return create.generateKey();
    }
    synchronized void saveKey(String name,String value) throws Exception {
        if(!name.matches("cloudflare|account|(nvidia|gemini)(\\.[a-z0-9_-]{1,60})?"))throw new IOException("Unknown provider.");
        value=value.trim().replaceFirst("(?i)^Bearer\\s+","");
        if(value.isEmpty()){keys.edit().remove(name).commit();return;}
        if(!value.matches("[\\x21-\\x7E]{10,512}"))throw new IOException("Check the API key format.");
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE,master());
        cipher.updateAAD(name.getBytes(StandardCharsets.UTF_8));
        String encrypted=b64(cipher.getIV())+"."+b64(cipher.doFinal(value.getBytes(StandardCharsets.UTF_8)));
        if(!keys.edit().putString(name,encrypted).commit()) throw new IOException("Android could not store this key.");
    }
    synchronized String key(String provider,String bot) throws Exception {
        String name=keys.contains(provider+"."+bot)?provider+"."+bot:provider;
        String payload=keys.getString(name,"");
        if(payload.isEmpty())throw new IOException("Add a "+provider+" key in Settings to use this feature.");
        String[] sections=payload.split("\\.");
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE,master(),new GCMParameterSpec(128,bytes(sections[0])));
        cipher.updateAAD(name.getBytes(StandardCharsets.UTF_8));
        return new String(cipher.doFinal(bytes(sections[1])),StandardCharsets.UTF_8);
    }
    JSONArray configured(){return new JSONArray(keys.getAll().keySet());}
    static String b64(byte[] b){return Base64.encodeToString(b,Base64.NO_WRAP);}
    static byte[] bytes(String s){return Base64.decode(s,Base64.DEFAULT);}
    static byte[] read(InputStream input,int limit) throws IOException {
        if(input==null) throw new IOException("Could not open this file.");
        try(InputStream in=input;ByteArrayOutputStream out=new ByteArrayOutputStream()){
            byte[] data=new byte[16384];
            for(int n;(n=in.read(data))!=-1;){
                if(n+out.size()>limit)throw new IOException("File exceeds "+(limit>>20)+" MB.");
                out.write(data,0,n);
            }
            return out.toByteArray();
        }
    }
    File file(String id)throws IOException{
        if(!id.matches("[a-f0-9-]{36}"))throw new IOException("Invalid file reference.");
        return new File(context.getFilesDir(),id);
    }
    JSONObject write(String name,byte[] data)throws Exception {
        if(data.length==0 || data.length>24*1024*1024)throw new IOException("Only nonempty files up to 24 MB are supported.");
        String id=UUID.randomUUID().toString();
        File dst=file(id);
        try(FileOutputStream out=new FileOutputStream(dst)){out.write(data);}
        catch(IOException e){dst.delete();throw e;}
        return new JSONObject().put("id",id).put("size",data.length)
            .put("name",name.replaceAll("[\\p{Cntrl}\\\\/:*?\"<>|]","_"));
    }
    byte[] readFile(String id)throws IOException{return read(new FileInputStream(file(id)),24*1024*1024);}
}
