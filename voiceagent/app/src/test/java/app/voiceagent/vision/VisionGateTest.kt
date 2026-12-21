package app.voiceagent.vision

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class VisionGateTest {

    private class Memory(var value: Boolean) : VisionStore {
        override fun read(): Boolean = value
        override fun write(value: Boolean) {
            this.value = value
        }
    }

    @Test
    fun itIsOffUntilSomeoneSaysYes() {
        val gate = VisionGate(Memory(false))
        assertEquals(VisionGate.Decision.OFF_BY_CHOICE, gate.decision())
        assertFalse(gate.allowed())
    }

    @Test
    fun theAnswerIsRemembered() {
        val memory = Memory(false)
        val gate = VisionGate(memory)
        gate.setAllowed(true)
        assertTrue(memory.value)
        assertTrue(VisionGate(memory).allowed())
        gate.setAllowed(false)
        assertFalse(VisionGate(memory).allowed())
    }

    @Test
    fun withPicturesOffItSaysWhatStillWorks() {
        val gate = VisionGate(Memory(false))
        assertTrue(gate.withoutPictures().contains("read the screen as text"))
    }
}
