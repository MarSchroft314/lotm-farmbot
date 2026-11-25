package com.lotm.farmbot.nightfall

import com.lotm.farmbot.LotmAccessibilityService

/** Thin wrapper translating Nightfall joystick/tap commands into smooth Accessibility gestures. */
class TouchController {
    @Volatile
    var isHolding = false
        private set

    fun tap(x: Float, y: Float) {
        release()
        Thread.sleep(35)
        LotmAccessibilityService.instance?.dispatchTap(x, y)
        Thread.sleep(320)
    }

    fun holdJoystick(ax: Float, ay: Float, tx: Float, ty: Float, urgent: Boolean = false) {
        val svc = LotmAccessibilityService.instance ?: return
        val ok = svc.holdJoystick(ax, ay, tx, ty, if (urgent) 120L else 280L)
        if (ok) isHolding = true
    }

    fun release() {
        if (!isHolding) return
        LotmAccessibilityService.instance?.releaseJoystick()
        isHolding = false
    }
}
