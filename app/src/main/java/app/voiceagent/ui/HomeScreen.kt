package app.voiceagent.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import app.voiceagent.R
import app.voiceagent.ui.theme.Palette

/** Where a step has got to, as the report names it. */
enum class StepStatus { PENDING, RUNNING, DONE, NOT_RUN, FAILED }

data class StepView(val id: Int, val text: String, val status: StepStatus)

data class PlanView(val sentence: String, val steps: List<StepView>)

@Composable
fun HomeScreen(
    state: AgentState,
    line: String,
    phrase: String,
    serviceConnected: Boolean,
    plan: PlanView?,
    onPhraseChange: (String) -> Unit,
    onSpeak: () -> Unit,
    onRun: () -> Unit,
    onConfirm: () -> Unit,
    onCancel: () -> Unit,
    onSettings: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Column(modifier = modifier.fillMaxSize().background(Palette.Ink)) {
    // The header belongs at the top of the screen; what sits between it and Settings is centred in
    // the space that is left, so a short page reads as composed rather than pinned and abandoned.
    Box(modifier = Modifier.fillMaxWidth().padding(start = 20.dp, end = 20.dp, top = 24.dp)) {
        Header()
    }
    Column(
        modifier = Modifier
            .weight(1f)
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 20.dp, vertical = 16.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp, Alignment.CenterVertically),
    ) {
        StatePanel(state)
        // While a plan is waiting for a yes, the card carries the sentence; printing it twice is
        // the same sentence in two places.
        if (line.isNotEmpty() && plan == null) {
            Text(line, style = MaterialTheme.typography.bodyLarge, color = Palette.Cream)
        }
        if (!serviceConnected) {
            Text(
                stringResource(R.string.status_service_off),
                style = MaterialTheme.typography.bodySmall,
                color = Palette.Kumkum,
            )
        }
        plan?.let { PlanCard(it, onConfirm, onCancel) }
        // With a confirmation on screen there is exactly one decision, and it is yes or no. The
        // command row and its Run button leave the screen until that decision is made.
        if (plan == null) CommandRow(phrase, onPhraseChange, onRun)
        // With a confirmation on screen there is one decision, yes or no. Speak steps back to a
        // quiet outline so it cannot compete with Confirm.
        val speakingIsPrimary = state != AgentState.CONFIRM
        Button(
            onClick = onSpeak,
            enabled = speakingIsPrimary,
            shape = RoundedCornerShape(16.dp),
            colors = ButtonDefaults.buttonColors(
                containerColor = Palette.Marigold,
                contentColor = Palette.Ink,
                disabledContainerColor = Palette.InkRaised,
                disabledContentColor = Palette.CreamQuiet,
            ),
            border = if (speakingIsPrimary) null else BorderStroke(1.dp, Palette.Hairline),
            modifier = Modifier.fillMaxWidth().height(56.dp),
        ) {
            Text(stringResource(R.string.action_speak), style = MaterialTheme.typography.labelLarge)
        }
    }
    // Pinned to the bottom: the screen above it is a short list, and a dead band under the last
    // control reads as an unfinished page.
    TextButton(
        onClick = onSettings,
        modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 10.dp),
    ) {
        Text(stringResource(R.string.action_settings), color = Palette.CreamQuiet)
    }
    }
}

@Composable
private fun Header() {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(14.dp)) {
        Image(
            painter = painterResource(R.drawable.eye_mark),
            contentDescription = null,
            modifier = Modifier.size(46.dp).clip(RoundedCornerShape(12.dp)),
        )
        Column {
            Text(
                stringResource(R.string.app_name),
                style = MaterialTheme.typography.headlineMedium,
                color = Palette.Cream,
            )
            Text(
                stringResource(R.string.tagline),
                style = MaterialTheme.typography.bodySmall,
                color = Palette.CreamQuiet,
            )
        }
    }
}

@Composable
private fun StatePanel(state: AgentState) {
    val accent = when (state) {
        AgentState.CONFIRM -> Palette.Marigold
        AgentState.ERROR -> Palette.Kumkum
        else -> Palette.Cream
    }
    Surface(
        color = Palette.InkRaised,
        shape = RoundedCornerShape(18.dp),
        border = BorderStroke(1.dp, Palette.Hairline),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(
            modifier = Modifier.padding(16.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            Image(
                painter = painterResource(state.icon),
                contentDescription = null,
                modifier = Modifier.size(34.dp),
            )
            Column {
                Text(
                    stringResource(state.label),
                    style = MaterialTheme.typography.labelLarge,
                    color = accent,
                    letterSpacing = 1.2.sp,
                )
                Text(
                    stringResource(state.detail),
                    style = MaterialTheme.typography.bodySmall,
                    color = Palette.CreamQuiet,
                )
            }
        }
    }
}

@Composable
private fun PlanCard(plan: PlanView, onConfirm: () -> Unit, onCancel: () -> Unit) {
    Surface(
        color = Palette.InkRaised,
        shape = RoundedCornerShape(18.dp),
        border = BorderStroke(1.dp, Palette.Hairline),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text(plan.sentence, style = MaterialTheme.typography.titleMedium, color = Palette.Cream)
            Text(
                stringResource(R.string.plan_title),
                style = MaterialTheme.typography.bodySmall,
                color = Palette.CreamQuiet,
                letterSpacing = 1.2.sp,
            )
            for (step in plan.steps) StepRow(step)
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Button(
                    onClick = onConfirm,
                    shape = RoundedCornerShape(14.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = Palette.Marigold,
                        contentColor = Palette.Ink,
                    ),
                ) { Text(stringResource(R.string.action_confirm)) }
                TextButton(onClick = onCancel) {
                    Text(stringResource(R.string.action_stop), color = Palette.Kumkum)
                }
            }
        }
    }
}

@Composable
private fun StepRow(step: StepView) {
    // Only the states he drew get a mark. A verified step has none of its own, so it is the word
    // "done" in leaf rather than an eighth drawing.
    val icon = when (step.status) {
        StepStatus.RUNNING -> R.drawable.state_plan
        StepStatus.FAILED -> R.drawable.state_error
        StepStatus.NOT_RUN -> R.drawable.state_stopped
        else -> 0
    }
    val word = when (step.status) {
        StepStatus.DONE -> R.string.step_done
        StepStatus.RUNNING -> R.string.step_running
        StepStatus.NOT_RUN -> R.string.step_not_run
        StepStatus.FAILED -> R.string.step_failed
        StepStatus.PENDING -> R.string.step_pending
    }
    val colour = when (step.status) {
        // Leaf on ink is too dark to read at a glance, and this word is the proof a step landed.
        StepStatus.DONE -> Palette.Cream
        StepStatus.FAILED -> Palette.Kumkum
        StepStatus.RUNNING -> Palette.Marigold
        else -> Palette.CreamQuiet
    }
    Row(
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp),
        modifier = Modifier.fillMaxWidth(),
    ) {
        if (icon != 0) {
            Image(painter = painterResource(icon), contentDescription = null, modifier = Modifier.size(24.dp))
        }
        Text(
            text = "${step.id}. ${step.text}",
            style = MaterialTheme.typography.bodyMedium,
            color = if (step.status == StepStatus.NOT_RUN) Palette.CreamQuiet else Palette.Cream,
            modifier = Modifier.weight(1f),
        )
        Text(
            text = stringResource(word),
            style = MaterialTheme.typography.bodyMedium,
            fontWeight = if (step.status == StepStatus.DONE) androidx.compose.ui.text.font.FontWeight.Medium else null,
            color = colour,
        )
    }
}

@Composable
private fun CommandRow(phrase: String, onPhraseChange: (String) -> Unit, onRun: () -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        OutlinedTextField(
            value = phrase,
            onValueChange = onPhraseChange,
            label = { Text(stringResource(R.string.command_hint)) },
            singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Text),
            modifier = Modifier.weight(1f),
        )
        Button(
            onClick = onRun,
            shape = RoundedCornerShape(14.dp),
            colors = ButtonDefaults.buttonColors(
                containerColor = Palette.Leaf,
                contentColor = Palette.Cream,
            ),
        ) { Text(stringResource(R.string.action_run)) }
    }
}

/** The line of copy used in reports and on screen when a run ends with steps left undone. */
@Composable
fun ReportLines(ran: List<Int>, notRun: List<Int>): List<String> {
    val out = ArrayList<String>()
    out.add(
        if (ran.isEmpty()) stringResource(R.string.report_none_ran)
        else stringResource(R.string.report_ran, ran.joinToString(", ")),
    )
    if (notRun.isNotEmpty()) out.add(stringResource(R.string.report_not_run, notRun.joinToString(", ")))
    return out
}

/** A colour used by the settings screen for a status dot. */
val ConnectedGreen: Color = Palette.Leaf
