package app.openchat.companion;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.view.Gravity;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.io.IOException;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URL;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** The Android client uses Brave's Custom Tabs session and its file and voice controls. */
public final class MainActivity extends Activity {
    private static final String ORIGIN = "http://127.0.0.1:8000";
    private static final String BRAVE = "com.brave.browser";
    private final ExecutorService executor = Executors.newSingleThreadExecutor();
    private TextView status;
    private Button start;
    private String ticket;
    private int attempt;

    private int dp(int n) {
        return Math.round(n * getResources().getDisplayMetrics().density);
    }

    private TextView line(LinearLayout parent, String text, int size, int color, int top) {
        TextView view = new TextView(this);
        view.setText(text);
        view.setTextSize(size);
        view.setTextColor(color);
        view.setLineSpacing(dp(3), 1);
        view.setPadding(0, dp(top), 0, 0);
        parent.addView(view, -1, -2);
        return view;
    }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        ScrollView screen = new ScrollView(this);
        screen.setFillViewport(true);
        screen.setBackgroundColor(0xff17181b);
        screen.setFitsSystemWindows(true);
        LinearLayout column = new LinearLayout(this);
        column.setPadding(dp(30), dp(56), dp(30), dp(52));
        column.setOrientation(LinearLayout.VERTICAL);
        column.setGravity(Gravity.CENTER_VERTICAL);
        screen.addView(column, new ViewGroup.LayoutParams(-1, -2));

        ImageView icon = new ImageView(this);
        icon.setImageResource(R.drawable.orbit);
        column.addView(icon, dp(74), dp(74));
        line(column, "OpenChat", 31, 0xfff3f5fa, 16).setTypeface(Typeface.DEFAULT_BOLD);
        status = line(column, "", 16, 0xffa9cef9, 10);
        line(column, "Connect this phone to your PC", 17, 0xfff3f5fa, 32).setTypeface(Typeface.DEFAULT_BOLD);
        line(column, "1   Install Brave on Android and connect the USB cable.", 15, 0xffc0c4cc, 12);
        line(column, "2   Enable USB debugging and approve your own PC on the phone.", 15, 0xffc0c4cc, 14);
        line(column, "3   Run OpenChat Android.bat on your PC. Leave the cable connected while chatting.", 15, 0xffc0c4cc, 14);
        start = new Button(this);
        start.setAllCaps(false);
        start.setTextColor(0xff0e1e31);
        start.setTextSize(16);
        GradientDrawable pill = new GradientDrawable();
        pill.setColor(0xffa9cffd);
        pill.setCornerRadius(dp(26));
        start.setBackground(pill);
        start.setOnClickListener(view -> connect());
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, dp(52));
        params.topMargin = dp(27);
        column.addView(start, params);
        line(column, "Your chats and bots stay on your PC. Brave handles downloads and microphone access.", 13, 0xff9da2ab, 18);
        setContentView(screen);
        receive(getIntent());
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        receive(intent);
    }

    private void receive(Intent intent) {
        String value = intent.getStringExtra("launch");
        intent.removeExtra("launch");
        ticket = value != null && value.matches("[A-Za-z0-9_-]{43}") ? value : null;
        connect();
    }

    private void connect() {
        int current = ++attempt;
        status.setText("Checking the USB connection…");
        start.setText("Connecting…");
        start.setEnabled(false);
        executor.execute(() -> {
            boolean ready = available();
            runOnUiThread(() -> {
                if (isFinishing() || isDestroyed() || current != attempt) return;
                start.setEnabled(true);
                start.setText("Try again");
                if (!ready) {
                    status.setText("Cannot reach OpenChat on your PC.");
                    return;
                }
                // No external intent can supply an arbitrary destination or a permanent key.
                String suffix = ticket == null ? "/" : "/login#launch=" + ticket;
                Intent tab = new Intent(Intent.ACTION_VIEW, Uri.parse(ORIGIN + suffix)).setPackage(BRAVE);
                Bundle extras = new Bundle();
                extras.putBinder("android.support.customtabs.extra.SESSION", null);
                extras.putInt("android.support.customtabs.extra.TOOLBAR_COLOR", 0xff17181b);
                tab.putExtras(extras);
                try {
                    startActivity(tab);
                    ticket = null;
                    finish();
                } catch (ActivityNotFoundException e) {
                    status.setText("Install Brave Browser on this phone, then try again.");
                }
            });
        });
    }

    private boolean available() {
        HttpURLConnection c = null;
        try {
            c = (HttpURLConnection)new URL(ORIGIN + "/login").openConnection(Proxy.NO_PROXY);
            c.setConnectTimeout(2500);
            c.setReadTimeout(3000);
            c.setUseCaches(false);
            c.setInstanceFollowRedirects(false);
            String id = c.getHeaderField("X-OpenChat-Instance");
            return c.getResponseCode() == 200 && id != null && id.matches("[a-f0-9]{32}");
        } catch (IOException e) {
            return false;
        } finally {
            if (c != null) c.disconnect();
        }
    }

    @Override protected void onDestroy() {
        ++attempt;
        ticket = null;
        executor.shutdownNow();
        super.onDestroy();
    }
}
