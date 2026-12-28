package app.openchat.mobile;

import android.graphics.*;
import android.graphics.pdf.PdfDocument;
import android.text.*;
import java.io.*;
import java.util.Locale;
import org.json.*;

/** Use the Android text shaper on multilingual pages to preserve script and font fallback. */
final class Report {
    private final PdfDocument pdf = new PdfDocument();
    private final TextPaint p = new TextPaint(Paint.ANTI_ALIAS_FLAG);
    private final int ink, accent, paper;
    private final String title;
    private int pageNumber, y;
    private PdfDocument.Page page;
    private Canvas canvas;
    private Report(JSONObject d,JSONObject t)throws Exception {
        ink=Color.parseColor("#"+t.getString("ink"));
        accent=Color.parseColor("#"+t.getString("accent"));
        paper=Color.parseColor("#"+t.getString("paper"));
        title=d.getString("title");
    }
    void font(int size,int color,boolean bold) {
        p.setTextSize(size);p.setColor(color);p.setTypeface(bold?Typeface.DEFAULT_BOLD:Typeface.DEFAULT);
    }
    void nextPage(){
        if(page!=null)pdf.finishPage(page);
        page=pdf.startPage(new PdfDocument.PageInfo.Builder(595,842,++pageNumber).create());
        canvas=page.getCanvas();canvas.drawColor(paper);
        font(10,accent,true);
        canvas.drawRect(46,32,67,36,p);
        canvas.drawText(TextUtils.ellipsize(title,p,435,TextUtils.TruncateAt.END).toString(),76,38,p);
        canvas.drawRect(46,790,548,791,p);
        canvas.drawText(String.format(Locale.ROOT,"%02d",pageNumber),522,812,p);y=65;
    }
    void write(String text,int size,int color,boolean bold){
        if(text.trim().isEmpty())return;
        font(size,color,bold);
        StaticLayout lines=StaticLayout.Builder.obtain(text,0,text.length(),p,500)
                .setLineSpacing(2,1.15f).setIncludePad(false).build();
        int i=0;
        while(i<lines.getLineCount()){
            if(y+lines.getLineBottom(i)-lines.getLineTop(i)>766){nextPage();font(size,color,bold);}
            int start=lines.getLineTop(i),end=i+1;
            while(end<lines.getLineCount()&&y+lines.getLineBottom(end)-start<=766)end++;
            int height=lines.getLineBottom(end-1)-start;
            canvas.save();canvas.clipRect(46,y,550,y+height);
            canvas.translate(47,y-start);lines.draw(canvas);canvas.restore();
            i=end;y+=height;
        }
        y+=9;
    }
    void illustration(JSONObject pictures,int index)throws Exception {
        String key=String.valueOf(index);
        if(pictures==null||!pictures.has(key))return;
        byte[] data=Store.bytes(pictures.getString(key));
        Bitmap picture=BitmapFactory.decodeByteArray(data,0,data.length);
        if(picture==null)throw new IOException("The illustration could not be decoded.");
        try{
            int side=index==0?275:205;
            if(y+side+20>766)nextPage();
            int x=(595-side)/2;
            canvas.drawBitmap(picture,null,new Rect(x,y,x+side,y+side),new Paint(Paint.FILTER_BITMAP_FLAG));
            y+=side+18;
        }finally{picture.recycle();}
    }
    static byte[] render(JSONObject doc,JSONObject style,JSONObject pictures)throws Exception {
        Report r=new Report(doc,style);
        try(ByteArrayOutputStream out=new ByteArrayOutputStream()){
            r.nextPage();r.write(r.title,29,r.ink,true);r.write(doc.optString("subtitle",""),14,r.accent,false);
            r.illustration(pictures,0);
            JSONArray sections=doc.getJSONArray("sections");
            if(doc.optBoolean("volume")){
                r.nextPage();
                r.write("Contents",22,r.ink,true);
                for(int i=0;i<sections.length();i++)r.write(String.format(Locale.ROOT,"%02d   ",i+1)+sections.getJSONObject(i).getString("heading"),14,r.accent,false);
                r.nextPage();
            }
            for(int i=0;i<sections.length();i++){
                if(r.y>(pictures!=null&&pictures.has(String.valueOf(i+1))?432:670))r.nextPage();
                r.y+=14;
                JSONObject s=sections.getJSONObject(i);
                r.write(String.format(Locale.ROOT,"%02d   ",i+1)+s.getString("heading"),17,r.accent,true);
                r.illustration(pictures,i+1);r.write(s.getString("body"),12,r.ink,false);
            }
            r.pdf.finishPage(r.page);r.page=null;r.pdf.writeTo(out);return out.toByteArray();
        }finally{
            if(r.page!=null)r.pdf.finishPage(r.page);
            r.pdf.close();
        }
    }
}
