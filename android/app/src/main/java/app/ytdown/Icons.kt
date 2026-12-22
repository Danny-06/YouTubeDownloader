package app.ytdown

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

/** The desktop app's icons (docs/android_design: each drawn on a 100 x 100 grid), drawn with the same shapes. */
enum class Ico { Download, Retry, Play, Folder, More, Back, ChevDown, ChevUp, ChevRight, Warn, Film, Note, Check,
    Trash, Close, Subtitles, List, Link, Search, Pause, ToStart, ToEnd, Prev, Next, Loop, MarkIn, MarkOut, Scissors }

@Composable
fun Icon(icon: Ico, color: Color, size: Dp = 20.dp, modifier: Modifier = Modifier) {
    Canvas(modifier.size(size)) {
        val k = this.size.minDimension / 100f
        draw(icon, color, k)
    }
}

private fun DrawScope.draw(icon: Ico, c: Color, k: Float) {
    fun p(x: Float, y: Float) = Offset(x * k, y * k)
    fun stroke(w: Float, round: Boolean = true) =
        Stroke(w * k, cap = if (round) StrokeCap.Round else StrokeCap.Butt, join = StrokeJoin.Round)
    fun line(x1: Float, y1: Float, x2: Float, y2: Float, w: Float, round: Boolean = true) =
        drawLine(c, p(x1, y1), p(x2, y2), w * k, if (round) StrokeCap.Round else StrokeCap.Butt)
    fun poly(vararg xy: Float, close: Boolean = false): Path = Path().apply {
        moveTo(xy[0] * k, xy[1] * k)
        var i = 2
        while (i < xy.size) { lineTo(xy[i] * k, xy[i + 1] * k); i += 2 }
        if (close) close()
    }
    fun fillPoly(vararg xy: Float) = drawPath(poly(*xy, close = true), c)
    fun strokePoly(w: Float, vararg xy: Float, round: Boolean = true) = drawPath(poly(*xy), c, style = stroke(w, round))
    when (icon) {
        Ico.Download -> {
            line(50f, 8f, 50f, 58f, 10f, round = false)
            fillPoly(26f, 42f, 74f, 42f, 50f, 70f)
            strokePoly(10f, 12f, 66f, 12f, 88f, 88f, 88f, 88f, 66f, round = false)
        }
        Ico.Retry -> {
            // M64,27.75 A28,28 0 1 0 76.3,61.6: most of a circle around (50,52)
            drawArc(c, -60f, -265f, false, p(22f, 24f), Size(56f * k, 56f * k), style = stroke(9f))
            fillPoly(78f, 36f, 70f, 16f, 56f, 38f)
        }
        Ico.Play -> fillPoly(27f, 15f, 27f, 85f, 85f, 50f)
        Ico.Folder -> {
            strokePoly(8.5f, 9f, 70f, 9f, 80f, 91f, 80f, 91f, 32f, 48f, 32f, 39f, 20f, 9f, 20f, 9f, 80f)
            line(9f, 45f, 91f, 45f, 8.5f, round = false)
        }
        Ico.More -> for (y in listOf(20f, 50f, 80f)) drawCircle(c, 8f * k, p(50f, y))
        Ico.Back -> {
            strokePoly(9f, 46f, 22f, 18f, 50f, 46f, 78f)
            line(18f, 50f, 84f, 50f, 9f)
        }
        Ico.ChevDown -> strokePoly(11f, 24f, 38f, 50f, 64f, 76f, 38f)
        Ico.ChevUp -> strokePoly(11f, 24f, 62f, 50f, 36f, 76f, 62f)
        Ico.ChevRight -> strokePoly(11f, 38f, 24f, 64f, 50f, 38f, 76f)
        Ico.Warn -> {
            drawPath(poly(50f, 14f, 92f, 86f, 8f, 86f, close = true), c, style = stroke(8f))
            line(50f, 42f, 50f, 62f, 8f)
            drawCircle(c, 5f * k, p(50f, 74f))
        }
        Ico.Film -> {
            drawRoundRect(c, p(4f, 14f), Size(92f * k, 72f * k), androidx.compose.ui.geometry.CornerRadius(10f * k))
            val holes = Color.Black.copy(alpha = 0.55f)
            for (x in listOf(10f, 78f)) for (y in listOf(22f, 43f, 64f)) {
                drawRect(holes, p(x, y), Size(12f * k, 13f * k))
            }
        }
        Ico.Note -> {
            drawOval(c, p(9f, 68f), Size(30f * k, 24f * k))
            drawOval(c, p(59f, 60f), Size(30f * k, 24f * k))
            fillPoly(31f, 16f, 89f, 6f, 89f, 25f, 31f, 35f)
            line(35f, 80f, 35f, 18f, 9f, round = false)
            line(85f, 72f, 85f, 10f, 9f, round = false)
        }
        Ico.Check -> strokePoly(13f, 16f, 54f, 40f, 78f, 84f, 26f)
        Ico.Trash -> {
            line(14f, 25f, 86f, 25f, 8.5f)
            strokePoly(8.5f, 38f, 25f, 40f, 12f, 60f, 12f, 62f, 25f)
            strokePoly(8.5f, 24f, 31f, 29f, 86f, 71f, 86f, 76f, 31f)
            line(42f, 42f, 42f, 74f, 6.5f)
            line(58f, 42f, 58f, 74f, 6.5f)
        }
        Ico.Close -> {
            line(22f, 22f, 78f, 78f, 9f)
            line(78f, 22f, 22f, 78f, 9f)
        }
        Ico.Pause -> {
            drawRect(c, p(24f, 16f), Size(18f * k, 68f * k))
            drawRect(c, p(58f, 16f), Size(18f * k, 68f * k))
        }
        Ico.ToStart -> {
            line(22f, 18f, 22f, 82f, 10f, round = false)
            fillPoly(80f, 18f, 80f, 82f, 32f, 50f)
        }
        Ico.ToEnd -> {
            line(78f, 18f, 78f, 82f, 10f, round = false)
            fillPoly(20f, 18f, 20f, 82f, 68f, 50f)
        }
        Ico.Prev -> strokePoly(11f, 62f, 20f, 32f, 50f, 62f, 80f)
        Ico.Next -> strokePoly(11f, 38f, 20f, 68f, 50f, 38f, 80f)
        Ico.Loop -> {
            strokePoly(8f, 20f, 58f, 20f, 34f, 74f, 34f)
            strokePoly(8f, 62f, 20f, 76f, 34f, 62f, 48f)
            strokePoly(8f, 80f, 42f, 80f, 66f, 26f, 66f)
            strokePoly(8f, 38f, 52f, 24f, 66f, 38f, 80f)
        }
        Ico.MarkIn -> {  // [▶
            strokePoly(8f, 30f, 14f, 12f, 14f, 12f, 86f, 30f, 86f)
            fillPoly(44f, 26f, 44f, 74f, 84f, 50f)
        }
        Ico.MarkOut -> {  // ◀]
            strokePoly(8f, 70f, 14f, 88f, 14f, 88f, 86f, 70f, 86f)
            fillPoly(56f, 26f, 56f, 74f, 16f, 50f)
        }
        Ico.Scissors -> {
            drawCircle(c, 13f * k, p(26f, 74f), style = Stroke(8f * k))
            drawCircle(c, 13f * k, p(74f, 74f), style = Stroke(8f * k))
            line(35f, 64f, 72f, 12f, 8f)
            line(65f, 64f, 28f, 12f, 8f)
        }
        Ico.Search -> {
            drawCircle(c, 30f * k, p(42f, 42f), style = Stroke(9f * k))
            line(64f, 64f, 86f, 86f, 9f)
        }
        Ico.Subtitles -> {
            drawRoundRect(c, p(6f, 18f), Size(88f * k, 64f * k), androidx.compose.ui.geometry.CornerRadius(12f * k),
                          style = Stroke(8.5f * k))
            line(22f, 56f, 52f, 56f, 9f, round = false)
            line(60f, 56f, 78f, 56f, 9f, round = false)
            line(22f, 69f, 40f, 69f, 9f, round = false)
            line(48f, 69f, 78f, 69f, 9f, round = false)
        }
        Ico.List -> for (y in listOf(24f, 50f, 76f)) {
            drawCircle(c, 7.5f * k, p(16f, y))
            line(34f, y, 88f, y, 10f, round = false)
        }
        Ico.Link -> rotate(-45f, p(50f, 50f)) {  // two rounded links and the bar between them
            drawPath(Path().apply {
                moveTo(40f * k, 34f * k); lineTo(20f * k, 34f * k)
                arcTo(androidx.compose.ui.geometry.Rect(4f * k, 34f * k, 36f * k, 66f * k), 270f, -180f, false)
                lineTo(40f * k, 66f * k)
            }, c, style = stroke(9f))
            drawPath(Path().apply {
                moveTo(60f * k, 34f * k); lineTo(80f * k, 34f * k)
                arcTo(androidx.compose.ui.geometry.Rect(64f * k, 34f * k, 96f * k, 66f * k), 270f, 180f, false)
                lineTo(60f * k, 66f * k)
            }, c, style = stroke(9f))
            line(32f, 50f, 68f, 50f, 9f)
        }
    }
}
