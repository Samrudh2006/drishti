package app.voiceagent.ui

import android.Manifest
import android.content.pm.PackageManager
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.core.content.ContextCompat
import app.voiceagent.R
import app.voiceagent.agent.AgentRunner
import app.voiceagent.agent.Plan
import app.voiceagent.agent.RunReport
import app.voiceagent.service.AgentAccessibilityService
import app.voiceagent.ui.theme.Palette
import app.voiceagent.ui.theme.VoiceAgentTheme
import app.voiceagent.voice.ModelCatalog
import app.voiceagent.voice.ModelConsent
import app.voiceagent.voice.ModelFetcher
import app.voiceagent.voice.ModelOffer
import app.voiceagent.voice.PlatformRecognizer
import app.voiceagent.voice.Speaker
import app.voiceagent.voice.VoiceController
import app.voiceagent.voice.VoiceOffer
import app.voiceagent.voiceid.MicrophoneClips
import app.voiceagent.voiceid.PrefsEnrolmentStore
import app.voiceagent.voiceid.SherpaSpeakerEmbedder
import app.voiceagent.voiceid.VoiceEnrolment

class MainActivity : ComponentActivity() {

    private var recognizer: PlatformRecognizer? = null
    private var speaker: Speaker? = null

    private val askMic = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (!granted) status = "microphone permission is needed to hear you"
    }

    private var status: String = ""

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        recognizer = PlatformRecognizer(this)
        speaker = Speaker(this)
        speaker?.prepare { }
        setContent {
            VoiceAgentTheme {
                var onSettings by remember { mutableStateOf(false) }
                var phrase by remember { mutableStateOf("") }
                var pendingPlan by remember { mutableStateOf<Plan?>(null) }
                var pendingToken by remember { mutableStateOf<app.voiceagent.agent.ConfirmGate.Token?>(null) }
                var report by remember { mutableStateOf<RunReport?>(null) }
                var offers by remember { mutableStateOf(emptyList<ModelOffer>()) }
                var voices by remember { mutableStateOf(emptyList<VoiceOffer>()) }
                var line by remember { mutableStateOf(getString(R.string.status_idle)) }
                var threshold by remember { mutableStateOf(0.45f) }
                var enrolled by remember { mutableStateOf(false) }
                var language by remember { mutableStateOf("te") }
                var state by remember { mutableStateOf(AgentState.HOLD) }
                var sentence by remember { mutableStateOf("") }
                val brainStore = remember { app.voiceagent.brain.PrefsBrainStore(applicationContext) }
                var brainKey by remember { mutableStateOf(brainStore.load().groqApiKey) }
                val controller = remember { VoiceController(applicationContext) }
                val runner = remember { AgentRunner(applicationContext) }
                val handler = remember { Handler(Looper.getMainLooper()) }

                fun say(text: String) {
                    state = AgentState.SAY
                    speaker?.say(text, language)
                    handler.postDelayed({ if (state == AgentState.SAY) state = AgentState.HOLD }, 2_500)
                }

                fun runPlan(plan: Plan, token: app.voiceagent.agent.ConfirmGate.Token?) {
                    state = AgentState.PLAN
                    val answer = runner.run(plan, token)
                    line = answer
                    pendingPlan = null
                    pendingToken = null
                    say(answer)
                }

                fun runPhrase() {
                    when (val outcome = runner.prepare(phrase)) {
                        is AgentRunner.Outcome.Refused -> {
                            pendingPlan = null
                            pendingToken = null
                            line = outcome.reason
                            state = AgentState.ERROR
                            speaker?.say(outcome.reason, language)
                        }
                        is AgentRunner.Outcome.Ready -> {
                            report = null
                            if (outcome.needsConfirmation) {
                                pendingPlan = outcome.plan
                                pendingToken = outcome.token
                                sentence = outcome.sentence
                                line = outcome.sentence
                                state = AgentState.CONFIRM
                                speaker?.say(outcome.sentence, language)
                            } else {
                                pendingPlan = null
                                pendingToken = null
                                runPlan(outcome.plan, outcome.token)
                            }
                        }
                    }
                }

                if (onSettings) {
                    SettingsScreen(
                        serviceConnected = AgentAccessibilityService.connected,
                        languageName = getString(
                            when (language) {
                                "te" -> R.string.language_te
                                "hi" -> R.string.language_hi
                                else -> R.string.language_en
                            },
                        ),
                        threshold = threshold,
                        enrolled = enrolled,
                        offers = offers.map { ModelConsent.asrRowText(it, controller.presentInApp(it)) },
                        voices = voices.map { ModelConsent.voiceRowText(it) },
                        line = status,
                        brainOn = brainStore.load().groqUsable,
                        brainKey = brainKey,
                        onBrainKey = {
                            brainKey = it
                            brainStore.save(brainStore.load().copy(groqApiKey = it))
                        },
                        onBrainOn = {
                            brainStore.save(brainStore.load().copy(groqEnabled = true))
                            status = if (brainStore.load().groqUsable) getString(R.string.brain_on)
                            else getString(R.string.brain_off_with_key)
                        },
                        onBrainOff = {
                            brainStore.save(brainStore.load().copy(groqEnabled = false))
                            status = getString(R.string.brain_local)
                        },
                        visionAllowed = app.voiceagent.vision.VisionGate(
                            app.voiceagent.vision.PrefsVisionStore(this@MainActivity),
                        ).allowed(),
                        onVisionOn = {
                            app.voiceagent.vision.VisionGate(
                                app.voiceagent.vision.PrefsVisionStore(this@MainActivity),
                            ).setAllowed(true)
                            status = getString(R.string.vision_on)
                        },
                        onVisionOff = {
                            app.voiceagent.vision.VisionGate(
                                app.voiceagent.vision.PrefsVisionStore(this@MainActivity),
                            ).setAllowed(false)
                            status = getString(R.string.vision_off)
                        },
                        bubblePermitted = app.voiceagent.overlay.BubbleService.permitted(this@MainActivity),
                        onShowBubble = {
                            if (app.voiceagent.overlay.BubbleService.permitted(this@MainActivity)) {
                                app.voiceagent.overlay.BubbleService.show(this@MainActivity)
                                status = getString(R.string.action_show_bubble)
                            } else {
                                startActivity(
                                    android.content.Intent(
                                        android.provider.Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                                        android.net.Uri.parse("package:app.drishti"),
                                    ),
                                )
                                status = getString(R.string.bubble_permission_missing)
                            }
                        },
                        onHideBubble = {
                            app.voiceagent.overlay.BubbleService.hide(this@MainActivity)
                            status = getString(R.string.action_hide_bubble)
                        },
                        onBack = { onSettings = false },
                        onSwitchLanguage = {
                            language = when (language) {
                                "te" -> "hi"
                                "hi" -> "en"
                                else -> "te"
                            }
                        },
                        onThresholdDown = { threshold = (threshold - 0.05f).coerceAtLeast(0.05f) },
                        onThresholdUp = { threshold = (threshold + 0.05f).coerceAtMost(0.95f) },
                        onDownloadSpeaker = {
                            Thread {
                                val fetcher = ModelFetcher(filesDir)
                                if (fetcher.isPresent(ModelCatalog.SPEAKER)) {
                                    status = "the speaker model is already on the phone"
                                } else {
                                    status = fetcher.fetch(ModelCatalog.SPEAKER) { done, total ->
                                        status = "speaker model: ${done / 1_000_000} of ${total / 1_000_000} MB"
                                    }
                                }
                            }.start()
                        },
                        onDownloadTelugu = {
                            Thread {
                                val fetcher = ModelFetcher(filesDir)
                                for (spec in listOf(ModelCatalog.TELUGU_TOKENS, ModelCatalog.TELUGU_MODEL)) {
                                    if (fetcher.isPresent(spec)) continue
                                    status = fetcher.fetch(spec) { done, total ->
                                        status = "${spec.id}: ${done / 1_000_000} of ${total / 1_000_000} MB"
                                    }
                                }
                            }.start()
                        },
                        onEnrol = {
                            Thread {
                                val store = PrefsEnrolmentStore(applicationContext)
                                val modelFile = java.io.File(filesDir, "speakers/wespeaker.onnx")
                                if (!modelFile.isFile) {
                                    status = "the speaker model is not on the phone yet (26.5 MB, Apache-2.0, not downloaded)"
                                    return@Thread
                                }
                                val embedder = SherpaSpeakerEmbedder(modelFile.absolutePath)
                                val enrolment = VoiceEnrolment(embedder, store)
                                enrolment.setThreshold(threshold)
                                val clips = ArrayList<VoiceEnrolment.Clip>()
                                for (i in 1..3) {
                                    val samples = MicrophoneClips.record(seconds = 3)
                                    if (samples == null) {
                                        status = "clip $i failed: no audio from the microphone"
                                        return@Thread
                                    }
                                    clips.add(VoiceEnrolment.Clip(samples))
                                }
                                val result = enrolment.enrol(clips)
                                if (result.isSuccess) {
                                    enrolled = true
                                    status = "enrolled from 3 clips, threshold %.2f".format(threshold)
                                } else {
                                    status = "enrolment failed: " + (result.exceptionOrNull()?.message ?: "unknown")
                                }
                                embedder.release()
                            }.start()
                        },
                        onCheckVoice = {
                            Thread {
                                val store = PrefsEnrolmentStore(applicationContext)
                                val embedder = SherpaSpeakerEmbedder(java.io.File(filesDir, "speakers/wespeaker.onnx").absolutePath)
                                val enrolment = VoiceEnrolment(embedder, store)
                                val samples = MicrophoneClips.record(seconds = 3)
                                val decision = if (samples == null) null else enrolment.verify(VoiceEnrolment.Clip(samples))
                                status = when {
                                    decision == null -> "no audio from the microphone"
                                    decision.accepted -> "voice accepted: " + decision.reason
                                    else -> "voice refused: " + decision.reason
                                }
                                embedder.release()
                            }.start()
                        },
                        onAskCost = { offers = controller.offers() },
                        onAskVoice = { voices = ModelConsent.voices() },
                        onReadScreen = {
                            val service = AgentAccessibilityService.instance
                            status = if (service == null) {
                                getString(R.string.status_service_off)
                            } else {
                                val snapshot = service.snapshot()
                                "readable=${snapshot.readable} nodes=${snapshot.nodes.size} pkg=${snapshot.foregroundPackage}"
                            }
                        },
                        modifier = Modifier.fillMaxSize().background(Palette.Ink),
                    )
                } else {
                    HomeScreen(
                        state = state,
                        line = line,
                        phrase = phrase,
                        serviceConnected = AgentAccessibilityService.connected,
                        plan = planView(pendingPlan, report, sentence),
                        onPhraseChange = { phrase = it },
                        onSpeak = {
                            if (ContextCompat.checkSelfPermission(this@MainActivity, Manifest.permission.RECORD_AUDIO)
                                == PackageManager.PERMISSION_GRANTED
                            ) {
                                state = AgentState.LISTEN
                                line = getString(R.string.listening_in, languageName(language))
                                recognizer?.setLanguage(language)
                                recognizer?.start(
                                    onHeard = { heard ->
                                        phrase = heard.text
                                        state = AgentState.HOLD
                                        line = "heard: ${heard.text}${if (heard.onDevice) " (on device)" else ""}"
                                    },
                                    onError = { message ->
                                        state = AgentState.ERROR
                                        line = message
                                        speaker?.say(message, language)
                                    },
                                )
                            } else {
                                askMic.launch(Manifest.permission.RECORD_AUDIO)
                            }
                        },
                        onRun = { runPhrase() },
                        onConfirm = {
                            val plan = pendingPlan
                            val token = pendingToken
                            if (plan != null) runPlan(plan, token)
                        },
                        onCancel = {
                            runner.cancel(pendingToken)
                            pendingPlan = null
                            pendingToken = null
                            state = AgentState.STOPPED
                            line = "stopped: nothing was done"
                        },
                        onSettings = { onSettings = true },
                        modifier = Modifier.fillMaxSize().background(Palette.Ink),
                    )
                }
            }
        }
    }

    private fun languageName(tag: String): String = getString(
        when (tag) {
            "te" -> R.string.language_te
            "hi" -> R.string.language_hi
            else -> R.string.language_en
        },
    )

    /** The plan as the screen shows it: the sentence it asks with, and where each step has got to. */
    private fun planView(plan: Plan?, report: RunReport?, sentence: String): PlanView? {
        if (plan == null) return null
        val done = report?.done ?: emptyList()
        val notRun = report?.notRun ?: emptyList()
        val failed = report?.failedStep
        val steps = plan.steps.map { step ->
            val status = when {
                done.contains(step.id) -> StepStatus.DONE
                failed == step.id -> StepStatus.FAILED
                notRun.contains(step.id) -> StepStatus.NOT_RUN
                report != null && report.stopped -> StepStatus.NOT_RUN
                else -> StepStatus.PENDING
            }
            StepView(step.id, step.say ?: step.action.toString(), status)
        }
        return PlanView(sentence, steps)
    }

    override fun onDestroy() {
        recognizer?.stop()
        speaker?.release()
        super.onDestroy()
    }
}
