// SPDX-License-Identifier: GPL-3.0-only
package org.questvrbridge.client;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.os.Bundle;
import android.view.*;
import android.widget.*;

public class Desks extends Activity {
    private Panel one, two;
    private LinearLayout panels;
    private Button button;
    private boolean started;
    private static final String CREDIT =
        "Based on VRmin by thevermin  ·  https://github.com/thevermin/vrmin";
    private static final int DARK = Color.rgb(12, 19, 29);

    boolean secondOnly() { return false; }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE | WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(DARK);
        LinearLayout bar = new LinearLayout(this);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.addView(label("Two Desks   /   View only", 16), new LinearLayout.LayoutParams(0,-2,1));
        if (!secondOnly()) {
            button = new Button(this);
            button.setAllCaps(false);
            button.setOnClickListener(v -> {
                if (Second.active != null) {
                    Second.active.finishAndRemoveTask();
                    return;
                }
                two.enabled(false);
                two.setVisibility(View.GONE);
                Intent intent = new Intent(this, Second.class).addFlags(Intent.FLAG_ACTIVITY_NEW_DOCUMENT);
                try { startActivity(intent); }
                catch (RuntimeException e) { refresh(); }
            });
            bar.addView(button);
        }
        root.addView(bar, new LinearLayout.LayoutParams(-1,-2));
        panels = new LinearLayout(this);
        panels.setBackgroundColor(Color.BLACK);
        root.addView(panels, new LinearLayout.LayoutParams(-1,0,1));
        if (!secondOnly()) {
            one = new Panel("1");
            panels.addView(one, new LinearLayout.LayoutParams(0,-1,1));
        }
        two = new Panel("2");
        panels.addView(two, new LinearLayout.LayoutParams(0,-1,1));
        root.addView(label(CREDIT, 11), new LinearLayout.LayoutParams(-1,-2));
        setContentView(root);
        if (!secondOnly()) Second.main = this;
    }

    private TextView label(String text, int size) {
        TextView t = new TextView(this);
        t.setTextColor(Color.rgb(194,224,239));
        t.setGravity(Gravity.CENTER);
        t.setPadding(8,6,8,6);
        t.setTextSize(size);
        t.setText(text);
        return t;
    }

    void refresh() {
        if (panels == null) return;
        boolean split = !secondOnly() && Second.active != null;
        if (button != null) button.setText(split ? "Bring Mac 2 back" : "Separate Mac 2");
        if (one != null) one.enabled(started);
        two.enabled(started && !split);
        two.setVisibility(split ? View.GONE : View.VISIBLE);
    }

    @Override protected void onStart() { super.onStart(); started = true; refresh(); }
    @Override protected void onStop() { started = false; refresh(); super.onStop(); }
    @Override protected void onDestroy() {
        if (Second.main == this) Second.main = null;
        super.onDestroy();
    }

    private final class Panel extends FrameLayout implements SurfaceHolder.Callback, Peer.UI {
        final SurfaceView display;
        final TextView badge, cover;
        final String slot;
        int vw, vh;
        Peer peer;
        boolean ready, active;

        Panel(String index) {
            super(Desks.this);
            slot = index;
            display = new SurfaceView(Desks.this);
            addView(display, new LayoutParams(-1,-1,Gravity.CENTER));
            display.getHolder().addCallback(this);
            badge = label("Mac " + slot, 12);
            badge.setBackgroundColor(DARK);
            addView(badge, new LayoutParams(-2,-2,Gravity.TOP | Gravity.START));
            cover = label("Mac " + slot + "\nConnecting", 16);
            cover.setBackgroundColor(DARK);
            addView(cover, new LayoutParams(-1,-1));
        }
        void enabled(boolean value) { active = value; if (value) startFeed(); else stopFeed(); }
        void startFeed() {
            if (!active || !ready || peer != null) return;
            peer = new Peer(Desks.this, slot, display.getHolder().getSurface(), this);
            peer.start();
        }
        void stopFeed() {
            if (peer != null) { peer.cancel(); peer = null; }
            cover.setText("Mac " + slot + "\nConnecting");
            cover.setVisibility(VISIBLE);
        }
        public void surfaceCreated(SurfaceHolder h) { ready = true; startFeed(); }
        public void surfaceChanged(SurfaceHolder h, int fmt, int width, int height) {}
        public void surfaceDestroyed(SurfaceHolder h) { ready = false; stopFeed(); }
        public void status(Peer owner, String text) {
            post(() -> {
                if (peer != owner) return;
                cover.setText("Mac " + slot + "\n" + text);
                cover.setVisibility(VISIBLE);
            });
        }
        public void video(Peer owner, int width, int height) {
            post(() -> {
                if (peer != owner) return;
                vw = width; vh = height;
                fit();
                cover.setVisibility(GONE);
            });
        }
        @Override protected void onSizeChanged(int w, int h, int oldW, int oldH) {
            super.onSizeChanged(w,h,oldW,oldH);
            fit();
        }
        void fit() {
            if (vw == 0 || getWidth() == 0 || getHeight() == 0) return;
            double f = Math.min((double)getWidth()/vw, (double)getHeight()/vh);
            display.setLayoutParams(new LayoutParams(Math.max(1,(int)(vw*f)), Math.max(1,(int)(vh*f)), Gravity.CENTER));
        }
    }
}
