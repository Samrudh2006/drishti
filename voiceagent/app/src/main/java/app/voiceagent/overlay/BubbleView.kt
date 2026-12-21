package app.voiceagent.overlay

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.unit.dp
import app.voiceagent.R
import app.voiceagent.ui.AgentState
import app.voiceagent.ui.theme.Palette

/**
 * The floating bubble: his mark on the ink ground, showing the state the agent is in. Tap opens the
 * app, a long press puts the bubble away, and dragging moves the window.
 */
@Composable
fun BubbleView(
    state: AgentState,
    onTap: () -> Unit,
    onLongPress: () -> Unit,
    onDrag: (Int, Int) -> Unit,
    modifier: Modifier = Modifier,
) {
    val icon = if (state == AgentState.HOLD) R.drawable.eye_mark else state.icon
    Box(
        modifier = modifier
            .size(56.dp)
            .clip(CircleShape)
            .background(Palette.InkRaised)
            .border(1.5.dp, Palette.Cream, CircleShape)
            .pointerInput(Unit) {
                detectTapGestures(
                    onTap = { onTap() },
                    onLongPress = { onLongPress() },
                )
            }
            .pointerInput(Unit) {
                detectDragGestures { change, dragAmount ->
                    change.consume()
                    onDrag(dragAmount.x.toInt(), dragAmount.y.toInt())
                }
            },
        contentAlignment = Alignment.Center,
    ) {
        Image(
            painter = painterResource(icon),
            contentDescription = null,
            modifier = Modifier
                .padding(6.dp)
                .size(if (state == AgentState.HOLD) 32.dp else 30.dp)
                .clip(if (state == AgentState.HOLD) CircleShape else CircleShape),
        )
    }
}
