package app.voiceagent.ui

import android.Manifest
import android.content.pm.PackageManager
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import app.voiceagent.R
import app.voiceagent.agent.AgentRunner
import app.voiceagent.agent.Plan
import app.voiceagent.brain.RecipeMatcher
import app.voiceagent.service.AgentAccessibilityService
import app.voiceagent.voice.ModelConsent
import app.voiceagent.voice.ModelOffer
import app.voiceagent.voice.PlatformRecognizer
import app.voiceagent.voice.Speaker
import app.voiceagent.voice.VoiceController
import app.voiceagent.voice.VoiceOffer

class MainActivity : ComponentActivity() {

    private val matcher = RecipeMatcher()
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
            MaterialTheme(colorScheme = darkColorScheme()) {
                Surface(modifier = Modifier.fillMaxSize()) {
                    var phrase by remember { mutableStateOf("") }
                    var pendingPlan by remember { mutableStateOf<Plan?>(null) }
                    var pendingToken by remember { mutableStateOf<app.voiceagent.agent.ConfirmGate.Token?>(null) }
                    var offers by remember { mutableStateOf(emptyList<ModelOffer>()) }
                    var voices by remember { mutableStateOf(emptyList<VoiceOffer>()) }
                    var line by remember { mutableStateOf(getString(R.string.status_idle)) }
                    var language by remember { mutableStateOf("te") }
                    val controller = remember { VoiceController(applicationContext) }
                    val runner = remember { AgentRunner(applicationContext) }

                    fun runPhrase() {
                        when (val outcome = runner.prepare(phrase)) {
                            is AgentRunner.Outcome.Refused -> {
                                pendingPlan = null
                                line = outcome.reason
                                speaker?.say(outcome.reason, language)
                            }
                            is AgentRunner.Outcome.Ready -> {
                                if (outcome.needsConfirmation) {
                                    pendingPlan = outcome.plan
                                    pendingToken = outcome.token
                                    line = outcome.sentence
                                    speaker?.say(outcome.sentence, language)
                                } else {
                                    pendingPlan = null
                                    pendingToken = null
                                    line = runner.run(outcome.plan, outcome.token)
                                    speaker?.say(line, language)
                                }
                            }
                        }
                    }

                    Column(
                        modifier = Modifier.fillMaxSize().padding(20.dp).verticalScroll(rememberScrollState()),
                        verticalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        Text(getString(R.string.app_name), style = MaterialTheme.typography.headlineMedium)
                        Text(
                            text = if (AgentAccessibilityService.connected) "Accessibility service: connected"
                            else getString(R.string.status_service_off),
                            color = if (AgentAccessibilityService.connected) Color(0xFF7FB69B) else Color(0xFFD98324),
                        )

                        Button(onClick = {
                            if (ContextCompat.checkSelfPermission(this@MainActivity, Manifest.permission.RECORD_AUDIO)
                                == PackageManager.PERMISSION_GRANTED
                            ) {
                                line = "listening in $language"
                                recognizer?.setLanguage(language)
                                recognizer?.start(
                                    onHeard = { heard ->
                                        phrase = heard.text
                                        line = "heard: ${heard.text}${if (heard.onDevice) " (on device)" else ""}"
                                    },
                                    onError = { message ->
                                        line = message
                                        speaker?.say(message, language)
                                    },
                                )
                            } else {
                                askMic.launch(Manifest.permission.RECORD_AUDIO)
                            }
                        }) {
                            Text("Speak")
                        }

                        Text("Language: $language")
                        Button(onClick = {
                            language = when (language) {
                                "te" -> "hi"
                                "hi" -> "en"
                                else -> "te"
                            }
                        }) {
                            Text("Switch language")
                        }

                        OutlinedTextField(
                            value = phrase,
                            onValueChange = { phrase = it },
                            label = { Text("Command, for example: lock chey") },
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Text),
                        )

                        Button(onClick = { runPhrase() }) { Text("Run") }

                        pendingPlan?.let { plan ->
                            Button(onClick = {
                                line = runner.run(plan, pendingToken)
                                speaker?.say(line, language)
                                pendingPlan = null
                                pendingToken = null
                            }) { Text("Confirm") }
                        }

                        Text(text = line)

                        Button(onClick = { offers = controller.offers() }) {
                            Text("What will the voice cost me?")
                        }
                        for (offer in offers) {
                            Text(ModelConsent.asrRowText(offer, controller.presentInApp(offer)))
                        }

                        Button(onClick = { voices = ModelConsent.voices() }) {
                            Text("Which voice will it speak with?")
                        }
                        for (voice in voices) {
                            Text(ModelConsent.voiceRowText(voice))
                        }

                        Button(onClick = {
                            val service = AgentAccessibilityService.instance
                            line = if (service == null) {
                                getString(R.string.status_service_off)
                            } else {
                                val snapshot = service.snapshot()
                                "readable=${snapshot.readable} nodes=${snapshot.nodes.size} pkg=${snapshot.foregroundPackage}"
                            }
                        }) { Text(getString(R.string.action_read_screen)) }
                    }
                }
            }
        }
    }

    override fun onDestroy() {
        recognizer?.stop()
        speaker?.release()
        super.onDestroy()
    }
}
