package app.voiceagent.agent

import java.util.concurrent.atomic.AtomicBoolean

/**
 * The stop. Anyone in the room can press it, it never asks for confirmation, and it takes effect at
 * the next boundary the executor checks - before a step, and before a dispatch.
 */
class StopSignal {
    private val stopped = AtomicBoolean(false)

    fun stop() {
        stopped.set(true)
    }

    fun reset() {
        stopped.set(false)
    }

    fun isStopped(): Boolean = stopped.get()
}
