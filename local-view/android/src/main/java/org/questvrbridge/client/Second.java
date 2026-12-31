// SPDX-License-Identifier: GPL-3.0-only
package org.questvrbridge.client;

public final class Second extends Desks {
    // Only visible activities own a stream. Stay connected on focus changes within multi-window.
    static Desks main;
    static Second active;
    @Override boolean secondOnly() { return true; }
    @Override protected void onStart() {
        active = this;
        if (main != null) main.refresh();
        super.onStart();
    }
    @Override protected void onStop() {
        super.onStop();
        if (active == this) active = null;
        if (main != null) main.refresh();
    }
}
