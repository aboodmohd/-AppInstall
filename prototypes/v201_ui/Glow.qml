import QtQuick

// Throwaway prototype helper: a soft radial wash behind large subject artwork.
Item {
    id: root
    property color glowColor: "#FFB35C"
    property real intensity: 0.30
    property real falloff: 0.56

    Canvas {
        id: canvas
        anchors.fill: parent
        property color tint: root.glowColor
        property real strength: root.intensity
        property real stop: root.falloff
        onTintChanged: requestPaint()
        onStrengthChanged: requestPaint()
        onStopChanged: requestPaint()
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        Component.onCompleted: requestPaint()
        onPaint: {
            var ctx = getContext("2d")
            ctx.clearRect(0, 0, width, height)
            var radius = Math.min(width, height) / 2
            var g = ctx.createRadialGradient(width / 2, height / 2, 0,
                                             width / 2, height / 2, radius)
            g.addColorStop(0, Qt.rgba(tint.r, tint.g, tint.b, strength))
            g.addColorStop(stop * 0.55, Qt.rgba(tint.r, tint.g, tint.b, strength * 0.48))
            g.addColorStop(stop, Qt.rgba(tint.r, tint.g, tint.b, strength * 0.12))
            g.addColorStop(1, Qt.rgba(tint.r, tint.g, tint.b, 0))
            ctx.fillStyle = g
            ctx.fillRect(0, 0, width, height)
        }
    }
}
