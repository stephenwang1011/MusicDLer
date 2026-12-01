package com.musicdl.android

import android.graphics.Bitmap
import androidx.activity.compose.setContent
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.lifecycle.ViewModelProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

@RunWith(AndroidJUnit4::class)
class ScreenDeviceTest {
    @get:Rule val compose = createAndroidComposeRule<MainActivity>()

    private fun capture(name: String) {
        compose.waitForIdle()
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val folder = File(context.filesDir, "screenshots").apply { mkdirs() }
        InstrumentationRegistry.getInstrumentation().uiAutomation.takeScreenshot().let { bitmap ->
            File(folder, "$name.png").outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
        }
    }

    @Test fun searchAndTaskScreensRenderInBothThemes() {
        val model = ViewModelProvider(compose.activity)[MusicViewModel::class.java]
        compose.runOnUiThread {
            compose.activity.setContent { MusicTheme(dark = false) { MusicScreen(model) } }
            model.ui.value = SearchUi(keyword = "浮夸", result = SearchPage((1..10).map {
                Song(Source.NETEASE, "$it", if (it == 1) "浮夸" else "浮夸 (Live)", "陈奕迅", if (it == 1) "U87" else "Eason Moving On Stage 1 (Live)")
            }, 50), searched = true)
        }
        compose.onAllNodesWithText("浮夸", useUnmergedTree = true)[0].assertExists()
        capture("search-light")
        compose.onNodeWithText("全选本页").performClick()
        compose.onNodeWithText("已选 10").assertExists()
        compose.onNodeWithText("设置", useUnmergedTree = true).performClick()
        compose.onNodeWithText("下载位置").assertExists()
        capture("settings-light")
        compose.runOnUiThread { compose.activity.setContent { MusicTheme(dark = true) { MusicScreen(model) } } }
        compose.onNodeWithText("搜索歌曲").assertDoesNotExist()
        capture("search-dark")
    }
}
