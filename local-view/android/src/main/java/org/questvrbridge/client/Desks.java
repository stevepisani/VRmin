// SPDX-License-Identifier: GPL-3.0-only
package org.questvrbridge.client;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.os.Bundle;
import android.view.*;
import android.widget.*;
import java.io.IOException;

public class Desks extends Activity {
    // Only STARTED activities own streams. A change of focus must not stop another visible task.
    // Index zero owns the main panel. All ownership transitions run on the UI thread.
    private static final Desks[] owners = new Desks[Config.MAX_WINDOWS + 1];
    private final Panel[] panes = new Panel[owners.length];
    private final Button[] buttons = new Button[owners.length];
    private int count;
    private boolean single;
    private static final String CREDIT =
        "Based on VRmin by thevermin  ·  https://github.com/thevermin/vrmin";
    private static final int DARK = Color.rgb(12, 19, 29);

    // A fixed, non-exported activity per detached slot prevents arbitrary slot selection via intents.
    int detachedSlot() { return 0; }

    private String name(int index) { return (single ? "Window " : "Mac ") + index; }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE | WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        single = getFileStreamPath("single").exists();
        if (single) {
            try (Config config = Peer.pairing(this, true, 1)) {
                count = config.count();
            } catch (IOException e) {
                setContentView(label("Invalid pairing. Pair windows again over USB.", 16));
                return;
            }
        } else {
            count = 2;
        }
        int detached = detachedSlot();
        if (detached > count) {
            finishAndRemoveTask();
            return;
        }

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(DARK);
        LinearLayout bar = new LinearLayout(this);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        String heading = detached != 0 ? name(detached) : (single ? "Single host" : "Two Desks");
        bar.addView(label(heading + "  /  View only", 15), new LinearLayout.LayoutParams(0,-2,1));
        if (detached == 0) {
            for (int i = 2; i <= count; i++) {
                final int slot = i;
                buttons[i] = action(bar, () -> toggle(slot));
                buttons[i].setText("Separate " + name(i));
            }
        } else {
            action(bar, this::finishAndRemoveTask).setText("Rejoin");
        }
        root.addView(bar, new LinearLayout.LayoutParams(-1,-2));
        LinearLayout panels = new LinearLayout(this);
        panels.setBackgroundColor(Color.BLACK);
        root.addView(panels, new LinearLayout.LayoutParams(-1,0,1));
        for (int i = 1; i <= count; i++) {
            if (detached != 0 && detached != i) continue;
            panes[i] = new Panel(i);
            panels.addView(panes[i], new LinearLayout.LayoutParams(0,-1,1));
        }
        root.addView(label(CREDIT, 11), new LinearLayout.LayoutParams(-1,-2));
        setContentView(root);
    }

    private Button action(LinearLayout bar, Runnable run) {
        Button b = new Button(this);
        b.setAllCaps(false);
        b.setTextSize(13);
        b.setOnClickListener(v -> run.run());
        bar.addView(b);
        return b;
    }

    private void toggle(int slot) {
        Desks other = owners[slot];
        if (other != null) {
            other.finishAndRemoveTask();
            return;
        }
        // Horizon OS multi-panel activities require an adjacent, independent task.
        Intent open = new Intent(this, slot == 2 ? Second.class : Third.class)
                .addFlags(Intent.FLAG_ACTIVITY_LAUNCH_ADJACENT
                        | Intent.FLAG_ACTIVITY_NEW_TASK
                        | Intent.FLAG_ACTIVITY_MULTIPLE_TASK);
        // Keep the panel here until the OS actually starts its separate window.
        try { startActivity(open); }
        catch (RuntimeException e) {
            Toast.makeText(this, "Separate windows unavailable. Use side by side.", Toast.LENGTH_SHORT).show();
        }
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

    private void refresh() {
        int detached = detachedSlot();
        for (int i = 1; i <= count; i++) {
            Panel p = panes[i];
            if (p == null) continue;
            boolean split = detached == 0 && owners[i] != null;
            if (buttons[i] != null) {
                buttons[i].setText(split ? "Rejoin " + name(i) : "Separate " + name(i));
            }
            p.enabled(!split && owners[detached] == this);
            p.setVisibility(split ? View.GONE : View.VISIBLE);
        }
    }

    @Override protected void onStart() {
        super.onStart();
        if (count == 0 || isFinishing()) return;
        int slot = detachedSlot();
        Desks previous = owners[slot];
        // Multiple-task launches can race with a second tap or a restored task.
        // Keep the existing visible decoder instead of opening a second stream.
        if (slot != 0 && previous != null && previous != this && !previous.isFinishing()) {
            finishAndRemoveTask();
            return;
        }
        owners[slot] = this;
        if (previous != null && previous != this) previous.refresh();
        if (slot != 0 && owners[0] != null) owners[0].refresh();
        refresh();
    }

    private void release() {
        int slot = detachedSlot();
        if (owners[slot] != this) return;
        owners[slot] = null;
        refresh();
        if (slot != 0 && owners[0] != null) owners[0].refresh();
    }

    @Override protected void onStop() { release(); super.onStop(); }
    @Override protected void onDestroy() { release(); super.onDestroy(); }

    private final class Panel extends FrameLayout implements SurfaceHolder.Callback, Peer.UI {
        final SurfaceView display;
        final TextView badge, cover;
        final int slot;
        int vw, vh;
        Peer peer;
        boolean ready, active;

        Panel(int index) {
            super(Desks.this);
            slot = index;
            display = new SurfaceView(Desks.this);
            display.setSecure(true);
            addView(display, new LayoutParams(-1,-1,Gravity.CENTER));
            display.getHolder().addCallback(this);
            badge = label(name(slot), 12);
            badge.setBackgroundColor(DARK);
            addView(badge, new LayoutParams(-2,-2,Gravity.TOP | Gravity.START));
            cover = label(name(slot) + "\nConnecting", 16);
            cover.setBackgroundColor(DARK);
            addView(cover, new LayoutParams(-1,-1));
        }
        void enabled(boolean value) { active = value; if (value) startFeed(); else stopFeed(); }
        void startFeed() {
            if (!active || !ready || peer != null) return;
            peer = new Peer(Desks.this, slot, single, display.getHolder().getSurface(), this);
            peer.start();
        }
        void stopFeed() {
            if (peer != null) { peer.cancel(); peer = null; }
            cover.setText(name(slot) + "\nConnecting");
            cover.setVisibility(VISIBLE);
        }
        public void surfaceCreated(SurfaceHolder h) { ready = true; startFeed(); }
        public void surfaceChanged(SurfaceHolder h, int fmt, int width, int height) {}
        public void surfaceDestroyed(SurfaceHolder h) { ready = false; stopFeed(); }
        public void status(Peer owner, String text) {
            post(() -> {
                if (peer != owner) return;
                cover.setText(name(slot) + "\n" + text);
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
