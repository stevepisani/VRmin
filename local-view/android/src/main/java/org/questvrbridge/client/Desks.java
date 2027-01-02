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
    private static final Desks[] owners = new Desks[Config.MAX_SOURCES + 1];
    private static final boolean[] paused = new boolean[owners.length];
    private final boolean[] hdmi = new boolean[owners.length];
    private final Panel[] panes = new Panel[owners.length];
    private final Button[] buttons = new Button[owners.length];
    private int count;
    private boolean single;
    private static final String CREDIT =
        "Based on VRmin by thevermin  ·  https://github.com/thevermin/vrmin";
    private static final int DARK = Color.rgb(12, 19, 29);

    // A fixed, non-exported activity per detached slot prevents arbitrary slot selection via intents.
    int detachedSlot() { return 0; }

    private String name(int index) {
        return (hdmi[index] ? "HDMI " : single ? "Window " : "Mac ") + index;
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE | WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        single = getFileStreamPath("single").exists();
        if (single) {
            try (Config config = Peer.pairing(this, true, 1)) {
                count = config.count();
                for (int i = 1; i <= count; i++) hdmi[i] = config.hdmi(i);
            } catch (IOException e) {
                setContentView(label("Invalid pairing. Pair sources again over USB.", 16));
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
        bar.addView(label(heading + "  /  View only", 15));
        if (detached == 0) {
            for (int i = 2; i <= count; i++) {
                final int slot = i;
                buttons[i] = action(bar, () -> toggle(slot));
                buttons[i].setText("Separate " + name(i));
            }
        } else {
            action(bar, this::finishAndRemoveTask).setText("Rejoin");
        }
        HorizontalScrollView actions = new HorizontalScrollView(this);
        actions.addView(bar);
        root.addView(actions, new LinearLayout.LayoutParams(-1,-2));
        PanelGrid panels = new PanelGrid();
        panels.setBackgroundColor(Color.BLACK);
        root.addView(panels, new LinearLayout.LayoutParams(-1,0,1));
        for (int i = 1; i <= count; i++) {
            if (detached != 0 && detached != i) continue;
            panes[i] = new Panel(i);
            panels.addView(panes[i]);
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
        Class<? extends Desks> target;
        switch (slot) {
            case 2: target = Second.class; break;
            case 3: target = Third.class; break;
            case 4: target = Fourth.class; break;
            case 5: target = Fifth.class; break;
            default: return;
        }
        Intent open = new Intent(this, target)
                .addFlags(Intent.FLAG_ACTIVITY_LAUNCH_ADJACENT
                        | Intent.FLAG_ACTIVITY_NEW_TASK
                        | Intent.FLAG_ACTIVITY_MULTIPLE_TASK);
        // Keep the panel here until the OS actually starts its separate window.
        try { startActivity(open); }
        catch (RuntimeException e) {
            Toast.makeText(this, "Separate windows unavailable. Use the tiled view.", Toast.LENGTH_SHORT).show();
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

    // Reflow visible panels without reparenting a SurfaceView or restarting its decoder.
    private final class PanelGrid extends ViewGroup {
        int visible, columns, tileWidth, tileHeight;
        PanelGrid() { super(Desks.this); }

        @Override protected void onMeasure(int widthSpec, int heightSpec) {
            int width = MeasureSpec.getSize(widthSpec), height = MeasureSpec.getSize(heightSpec);
            setMeasuredDimension(width, height);
            visible = 0;
            for (int i = 0; i < getChildCount(); i++)
                if (getChildAt(i).getVisibility() != GONE) visible++;
            if (visible == 0) return;
            // Choose the grid with the largest 16:9 source preview in each tile.
            int best = -1;
            for (int cols = 1; cols <= visible; cols++) {
                int rows = (visible + cols - 1) / cols;
                int score = Math.min(width / cols * 9, height / rows * 16);
                if (score > best) {
                    best = score;
                    columns = cols;
                    tileWidth = width / cols;
                    tileHeight = height / rows;
                }
            }
            for (int i = 0; i < getChildCount(); i++) {
                View child = getChildAt(i);
                if (child.getVisibility() != GONE)
                    child.measure(MeasureSpec.makeMeasureSpec(tileWidth, MeasureSpec.EXACTLY),
                            MeasureSpec.makeMeasureSpec(tileHeight, MeasureSpec.EXACTLY));
            }
        }

        @Override protected void onLayout(boolean changed, int l, int t, int r, int b) {
            int index = 0;
            for (int i = 0; i < getChildCount(); i++) {
                View child = getChildAt(i);
                if (child.getVisibility() == GONE) continue;
                int row = index / columns;
                int inRow = Math.min(columns, visible - row * columns);
                int x = (getWidth() - tileWidth * inRow) / 2 + (index % columns) * tileWidth;
                int y = tileHeight * row;
                child.layout(x, y, x + tileWidth, y + tileHeight);
                index++;
            }
        }
    }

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
            cover = label(name(slot) + "\nConnecting", 16);
            cover.setBackgroundColor(DARK);
            addView(cover, new LayoutParams(-1,-1));
            badge = label("", 12);
            badge.setBackgroundColor(DARK);
            badge.setOnClickListener(v -> {
                paused[slot] = !paused[slot];
                enabled(active);
            });
            addView(badge, new LayoutParams(-2,-2,Gravity.TOP | Gravity.START));
        }
        void enabled(boolean value) {
            active = value;
            badge.setText(name(slot) + (paused[slot] ? " · Resume" : " · Pause"));
            if (value && !paused[slot]) startFeed(); else stopFeed();
        }
        void startFeed() {
            if (!active || paused[slot] || !ready || peer != null) return;
            cover.setText(name(slot) + "\nConnecting");
            peer = new Peer(Desks.this, slot, single, hdmi[slot], display.getHolder().getSurface(), this);
            peer.start();
        }
        void stopFeed() {
            if (peer != null) { peer.cancel(); peer = null; }
            cover.setText(name(slot) + (paused[slot] ? "\nPaused" : "\nConnecting"));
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
