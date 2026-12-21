package app.voiceagent.ui

import androidx.annotation.DrawableRes
import androidx.annotation.StringRes
import app.voiceagent.R

/**
 * The seven states, each with the drawing he made for it. Every one of them is a state the app is
 * actually in: hold when nothing is running, listen while the microphone is open, confirm while a
 * plan waits for a yes, say while an answer is spoken, plan while steps are being carried out,
 * stopped when a plan is cancelled, error when it refuses or a step does not land.
 */
enum class AgentState(
    @StringRes val label: Int,
    @StringRes val detail: Int,
    @DrawableRes val icon: Int,
) {
    HOLD(R.string.state_hold, R.string.state_hold_detail, R.drawable.state_hold),
    LISTEN(R.string.state_listen, R.string.state_listen_detail, R.drawable.state_listen),
    CONFIRM(R.string.state_confirm, R.string.state_confirm_detail, R.drawable.state_confirm),
    SAY(R.string.state_say, R.string.state_say_detail, R.drawable.state_say),
    PLAN(R.string.state_plan, R.string.state_plan_detail, R.drawable.state_plan),
    STOPPED(R.string.state_stopped, R.string.state_stopped_detail, R.drawable.state_stopped),
    ERROR(R.string.state_error, R.string.state_error_detail, R.drawable.state_error),
}
