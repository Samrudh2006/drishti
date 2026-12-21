package app.voiceagent.brain

import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config

/** The brain is off on a fresh install, and the key alone does not turn it on. */
@RunWith(AndroidJUnit4::class)
@Config(sdk = [34])
class PrefsBrainStoreTest {

    private val store = PrefsBrainStore(ApplicationProvider.getApplicationContext())

    @Test
    fun aFreshInstallHasNoNetworkBrain() {
        val settings = store.load()
        assertFalse(settings.groqEnabled)
        assertFalse(settings.groqUsable)
        assertEquals("", settings.groqApiKey)
        assertFalse(settings.visionUsable)
    }

    @Test
    fun aKeyWithoutTheSwitchIsStillOff() {
        store.save(BrainSettings(groqEnabled = false, groqApiKey = "k"))
        assertFalse(store.load().groqUsable)
    }

    @Test
    fun theSwitchAndAKeyTogetherMakeItUsable() {
        store.save(BrainSettings(groqEnabled = true, groqApiKey = "k"))
        val settings = store.load()
        assertTrue(settings.groqUsable)
        assertFalse("vision still needs its own switch and consent", settings.visionUsable)
    }
}
