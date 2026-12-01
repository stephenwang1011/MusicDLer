package com.musicdl.android

import android.content.Intent
import android.content.pm.ApplicationInfo
import android.graphics.Bitmap
import android.graphics.Rect
import android.view.accessibility.AccessibilityNodeInfo
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

@RunWith(AndroidJUnit4::class)
class ReleaseSmokeTest {
    @Test fun releaseLaunchesWithEqualWidthSelectors() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val context = instrumentation.targetContext
        assumeTrue("Release-only smoke check", context.applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE == 0)
        val intent = checkNotNull(context.packageManager.getLaunchIntentForPackage(context.packageName))
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK)
        context.startActivity(intent)
        val automation = instrumentation.uiAutomation
        fun find(node: AccessibilityNodeInfo?, label: String): AccessibilityNodeInfo? {
            if (node == null) return null
            if (node.text?.toString()?.contains(label) == true) return node
            for (i in 0 until node.childCount) find(node.getChild(i), label)?.let { return it }
            return null
        }
        val deadline = System.currentTimeMillis() + 10000
        var source: AccessibilityNodeInfo? = null
        var quality: AccessibilityNodeInfo? = null
        while (System.currentTimeMillis() < deadline) {
            val root = automation.rootInActiveWindow
            source = find(root, "音乐源"); quality = find(root, "下载音质")
            if (source != null && quality != null) break
            Thread.sleep(100)
        }
        assertNotNull("Music source selector missing", source)
        assertNotNull("Quality selector missing", quality)
        val left = Rect(); val right = Rect()
        source!!.getBoundsInScreen(left); quality!!.getBoundsInScreen(right)
        assertTrue("Selectors have unequal widths: $left / $right", kotlin.math.abs(left.width() - right.width()) <= 1)
        assertTrue(left.right < right.left)
        val image = automation.takeScreenshot()
        val folder = context.getExternalFilesDir("verification")!!
        folder.mkdirs()
        File(folder, "release-search.png").outputStream().use { image.compress(Bitmap.CompressFormat.PNG, 100, it) }
        println("Release selectors: source=${left.width()} px, quality=${right.width()} px")
    }
}
