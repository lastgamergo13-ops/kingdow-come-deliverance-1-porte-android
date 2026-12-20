package com.nx.android

import android.app.Application
import com.nx.android.data.AppLocale
import com.nx.android.data.AdbPairing
import com.nx.android.data.CommunityRepository
import com.nx.android.app.AppProcess
import dagger.hilt.android.HiltAndroidApp
import javax.inject.Inject

/**
 * The app's own wiring: every long-lived object is built here, once, and flows one way from here — the UI
 * takes what it shows, the service takes what it runs. Nothing else builds these.
 */
@HiltAndroidApp
class NxApp : Application() {

    val isMainProcess: Boolean by lazy(LazyThreadSafetyMode.NONE) { AppProcess.isMainProcess(this) }

    @Inject lateinit var locale: AppLocale
    @Inject lateinit var community: CommunityRepository

    override fun onCreate() {
        super.onCreate()
        AppProcess.markStarted()
        if (isMainProcess) AdbPairing.attach(this, locale)
        // the community configs the APK carries land in the app's configs, in the background, once
        if (isMainProcess) Thread { runCatching { community.installBundled() } }.apply { isDaemon = true }.start()
    }
}
