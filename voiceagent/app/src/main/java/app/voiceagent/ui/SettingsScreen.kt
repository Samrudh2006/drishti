package app.voiceagent.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import app.voiceagent.R
import app.voiceagent.ui.theme.Palette

/** Everything that used to be a button in a list: the voice, the models, and the screen reader. */
@Composable
fun SettingsScreen(
    serviceConnected: Boolean,
    languageName: String,
    threshold: Float,
    enrolled: Boolean,
    offers: List<String>,
    voices: List<String>,
    line: String,
    brainOn: Boolean,
    brainKey: String,
    onBrainKey: (String) -> Unit,
    onBrainOn: () -> Unit,
    onBrainOff: () -> Unit,
    visionAllowed: Boolean,
    onVisionOn: () -> Unit,
    onVisionOff: () -> Unit,
    bubblePermitted: Boolean,
    onShowBubble: () -> Unit,
    onHideBubble: () -> Unit,
    onBack: () -> Unit,
    onSwitchLanguage: () -> Unit,
    onThresholdDown: () -> Unit,
    onThresholdUp: () -> Unit,
    onDownloadSpeaker: () -> Unit,
    onDownloadTelugu: () -> Unit,
    onEnrol: () -> Unit,
    onCheckVoice: () -> Unit,
    onAskCost: () -> Unit,
    onAskVoice: () -> Unit,
    onReadScreen: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Column(
        modifier = modifier
            .fillMaxSize()
            .background(Palette.Ink)
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 20.dp, vertical = 24.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            Text(
                stringResource(R.string.settings_title),
                style = MaterialTheme.typography.headlineMedium,
                color = Palette.Cream,
                modifier = Modifier.weight(1f),
            )
            TextButton(onClick = onBack) {
                Text(stringResource(R.string.action_back), color = Palette.Marigold)
            }
        }

        Panel {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(
                    text = if (serviceConnected) stringResource(R.string.status_service_on)
                    else stringResource(R.string.status_service_off),
                    style = MaterialTheme.typography.bodyMedium,
                    color = if (serviceConnected) Palette.Cream else Palette.Kumkum,
                )
            }
            TextButton(onClick = onReadScreen) {
                Text(stringResource(R.string.action_read_screen), color = Palette.Cream)
            }
        }

        Panel {
            Text(stringResource(R.string.label_language_named, languageName), color = Palette.Cream, style = MaterialTheme.typography.bodyMedium)
            Secondary(stringResource(R.string.action_switch_language), onSwitchLanguage)
        }

        Panel {
            Text(stringResource(R.string.label_threshold, threshold), color = Palette.Cream, style = MaterialTheme.typography.bodyMedium)
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Secondary(stringResource(R.string.action_threshold_down), onThresholdDown)
                Secondary(stringResource(R.string.action_threshold_up), onThresholdUp)
            }
        }

        Panel {
            Text(stringResource(R.string.label_voice_id), color = Palette.Cream, style = MaterialTheme.typography.bodyMedium)
            Secondary(
                stringResource(if (enrolled) R.string.action_enrol_again else R.string.action_enrol),
                onEnrol,
            )
            Secondary(stringResource(R.string.action_check_voice), onCheckVoice)
        }

        Panel {
            Text(stringResource(R.string.brain_title), color = Palette.Cream, style = MaterialTheme.typography.bodyMedium)
            Text(
                when {
                    brainOn -> stringResource(R.string.brain_on)
                    brainKey.isNotBlank() -> stringResource(R.string.brain_off_with_key)
                    else -> stringResource(R.string.brain_local)
                },
                color = Palette.CreamQuiet,
                style = MaterialTheme.typography.bodySmall,
            )
            OutlinedTextField(
                value = brainKey,
                onValueChange = onBrainKey,
                label = { Text(stringResource(R.string.brain_key_hint)) },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Secondary(stringResource(R.string.action_brain_on), onBrainOn)
                Secondary(stringResource(R.string.action_brain_off), onBrainOff)
            }
        }

        Panel {
            Text(stringResource(R.string.vision_title), color = Palette.Cream, style = MaterialTheme.typography.bodyMedium)
            Text(
                stringResource(if (visionAllowed) R.string.vision_on else R.string.vision_off),
                color = Palette.CreamQuiet,
                style = MaterialTheme.typography.bodySmall,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Secondary(stringResource(R.string.action_vision_on), onVisionOn)
                Secondary(stringResource(R.string.action_vision_off), onVisionOff)
            }
        }

        Panel {
            Text(stringResource(R.string.bubble_label), color = Palette.Cream, style = MaterialTheme.typography.bodyMedium)
            if (!bubblePermitted) {
                Text(
                    stringResource(R.string.bubble_permission_missing),
                    color = Palette.CreamQuiet,
                    style = MaterialTheme.typography.bodySmall,
                )
            }
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Secondary(stringResource(R.string.action_show_bubble), onShowBubble)
                Secondary(stringResource(R.string.action_hide_bubble), onHideBubble)
            }
        }

        Panel {
            Secondary(stringResource(R.string.action_download_speaker), onDownloadSpeaker)
            Secondary(stringResource(R.string.action_download_telugu), onDownloadTelugu)
        }

        Panel {
            Secondary(stringResource(R.string.action_ask_cost), onAskCost)
            for (offer in offers) RowText(offer)
            Secondary(stringResource(R.string.action_ask_voice), onAskVoice)
            for (voice in voices) RowText(voice)
        }

        if (line.isNotEmpty()) {
            Text(line, style = MaterialTheme.typography.bodyMedium, color = Palette.Cream)
        }
    }
}

@Composable
private fun Panel(content: @Composable () -> Unit) {
    Surface(
        color = Palette.InkRaised,
        shape = RoundedCornerShape(18.dp),
        border = BorderStroke(1.dp, Palette.Hairline),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            content()
        }
    }
}

@Composable
private fun RowText(text: String) {
    Text(text, style = MaterialTheme.typography.bodySmall, color = Palette.CreamQuiet)
}

@Composable
private fun Secondary(label: String, onClick: () -> Unit) {
    Button(
        onClick = onClick,
        shape = RoundedCornerShape(14.dp),
        colors = ButtonDefaults.buttonColors(
            containerColor = Palette.Ink,
            contentColor = Palette.Cream,
        ),
        border = BorderStroke(1.dp, Palette.Hairline),
    ) { Text(label) }
}
