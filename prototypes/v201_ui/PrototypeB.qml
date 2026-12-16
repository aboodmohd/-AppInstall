import QtQuick

// PROTOTYPE B — Halo Focus (throwaway, not production code)
// Question: can a single centered composition with a persistent halo ring,
// stacked actions, and a tall silhouette feel calmer and more premium than
// a split-pane layout?
Item {
    id: root
    property bool dark: true
    property bool snapshotMode: false
    property string stage: "review"   // review | installing | success | failure
    property real progress: 0.0
    property bool techOpen: false
    property bool failTechOpen: false
    property bool launchFlash: false

    // Palette — graphite + warm ember accent.
    readonly property color bg: dark ? "#0B0C0F" : "#F5F4F0"
    readonly property color bgEdge: dark ? "#07080A" : "#EBE9E3"
    readonly property color text: dark ? "#F6F5F1" : "#15171A"
    readonly property color textSecondary: dark ? "#A2A7AF" : "#5C6168"
    readonly property color textTertiary: dark ? "#7B818A" : "#666B72"
    readonly property color hairline: dark ? "#24272D" : "#D8D5CD"
    readonly property color insetBg: dark ? "#14161A" : "#E9E6DF"
    readonly property color ghostHover: dark ? "#1A1D22" : "#E4E1D9"
    readonly property color ghostBorder: dark ? "#2D3138" : "#CDC9C0"
    readonly property color accent: dark ? "#EAA65E" : "#B4621C"
    readonly property color accentHover: dark ? "#F3B673" : "#C47128"
    readonly property color accentPressed: dark ? "#DB9750" : "#A35716"
    readonly property color accentInk: dark ? "#1A130B" : "#FFF9F2"
    readonly property color glowColor: dark ? "#F3A756" : "#E5964A"
    readonly property color warning: dark ? "#E8B16A" : "#9B5B16"
    readonly property color success: dark ? "#7CD9B2" : "#137A5A"
    readonly property color danger: dark ? "#F18C7C" : "#B33A2B"
    readonly property color focusRing: dark ? "#FFD7A3" : "#8A4A0E"

    readonly property var steps: [
        { "label": "Verifying", "at": 0.12 },
        { "label": "Preparing", "at": 0.28 },
        { "label": "Copying", "at": 0.88 },
        { "label": "Launcher", "at": 1.0 }
    ]
    readonly property int currentStep: {
        for (var i = 0; i < steps.length; i++) {
            var start = i === 0 ? 0 : steps[i - 1].at
            if (progress >= start && progress < steps[i].at) return i
        }
        return steps.length - 1
    }
    readonly property string currentDetail: progress < 0.28
        ? "Checking format and local file"
        : (progress < 0.88 ? "128.6 MB into your account"
                           : "Adding Lumen to your applications")
    function stepPercent() {
        return Math.max(0, Math.min(100, Math.round(progress * 100)))
    }

    onStageChanged: {
        if (stage === "installing") {
            if (snapshotMode) {
                progress = 0.64
            } else {
                progress = 0.0
                installTimer.restart()
            }
        } else {
            installTimer.stop()
        }
        if (stage === "review") {
            techOpen = false
            failTechOpen = false
            launchFlash = false
        }
    }

    Component.onCompleted: {
        if (stage === "installing") {
            if (snapshotMode) progress = 0.64
            else installTimer.restart()
        }
    }

    Timer {
        id: installTimer
        interval: 85
        repeat: true
        onTriggered: {
            if (root.snapshotMode) return
            root.progress = Math.min(1, root.progress + 0.014 + 0.004 * Math.sin(root.progress * 19))
            if (root.progress >= 0.999) {
                root.progress = 1
                stop()
                root.stage = "success"
            }
        }
    }

    Timer {
        id: flashTimer
        interval: 1700
        onTriggered: root.launchFlash = false
    }

    // ── Background ──────────────────────────────────────────────────────
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0.0; color: root.bg }
            GradientStop { position: 1.0; color: root.bgEdge }
        }
    }

    Glow {
        anchors.horizontalCenter: parent.horizontalCenter
        y: 26
        width: 480
        height: 480
        glowColor: root.glowColor
        intensity: root.stage === "success" ? 0.26
                 : (root.stage === "failure" ? 0.12 : 0.22)
        falloff: 0.62
        Behavior on intensity { NumberAnimation { duration: 420; easing.type: Easing.OutCubic } }
    }

    Text {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        anchors.topMargin: 30
        text: "APPINSTALL"
        color: root.textTertiary
        font.family: "Adwaita Sans"
        font.pixelSize: 10
        font.weight: Font.DemiBold
        font.letterSpacing: 2.0
    }

    // ── Persistent artwork + halo ring ──────────────────────────────────
    Item {
        id: halo
        width: 214
        height: 214
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        anchors.topMargin: 58
        scale: root.stage === "installing" ? 0.965 : 1.0
        opacity: root.stage === "failure" ? 0.9 : 1.0
        Behavior on scale { NumberAnimation { duration: 480; easing.type: Easing.OutCubic } }
        Behavior on opacity { NumberAnimation { duration: 320; easing.type: Easing.OutCubic } }

        Canvas {
            id: ring
            anchors.fill: parent
            property real prog: root.progress
            property string mode: root.stage
            property color arcColor: root.stage === "success" ? root.success
                                    : (root.stage === "failure" ? root.danger : root.accent)
            property color trackColor: root.hairline
            onProgChanged: requestPaint()
            onModeChanged: requestPaint()
            onArcColorChanged: requestPaint()
            onTrackColorChanged: requestPaint()
            onWidthChanged: requestPaint()
            onHeightChanged: requestPaint()
            Component.onCompleted: requestPaint()

            onPaint: {
                var ctx = getContext("2d")
                ctx.clearRect(0, 0, width, height)
                var cx = width / 2
                var cy = height / 2
                var r = width / 2 - 7
                var top = -Math.PI / 2

                ctx.lineCap = "round"
                ctx.lineWidth = 2
                ctx.strokeStyle = trackColor
                ctx.beginPath()
                ctx.arc(cx, cy, r, 0, Math.PI * 2)
                ctx.stroke()

                var frac = 0
                if (mode === "installing") frac = Math.max(0.0, Math.min(1.0, prog))
                else if (mode === "success") frac = 1
                else if (mode === "failure") frac = 0.26

                if (mode === "review") {
                    // Small ready dot resting at the top of the orbit.
                    ctx.beginPath()
                    ctx.arc(cx, cy - r, 5.5, 0, Math.PI * 2)
                    ctx.fillStyle = Qt.rgba(arcColor.r, arcColor.g, arcColor.b, 0.18)
                    ctx.fill()
                    ctx.beginPath()
                    ctx.arc(cx, cy - r, 2.8, 0, Math.PI * 2)
                    ctx.fillStyle = arcColor
                    ctx.fill()
                } else if (frac > 0) {
                    // Soft bloom beneath the arc, then the crisp arc.
                    ctx.lineWidth = 9
                    ctx.strokeStyle = Qt.rgba(arcColor.r, arcColor.g, arcColor.b, 0.12)
                    ctx.beginPath()
                    ctx.arc(cx, cy, r, top, top + Math.PI * 2 * frac)
                    ctx.stroke()
                    ctx.lineWidth = 3
                    ctx.strokeStyle = arcColor
                    ctx.beginPath()
                    ctx.arc(cx, cy, r, top, top + Math.PI * 2 * frac)
                    ctx.stroke()
                }
            }
        }

        Image {
            anchors.centerIn: parent
            width: 138
            height: 138
            source: "assets/lumen.png"
            sourceSize: Qt.size(276, 276)
            smooth: true
            fillMode: Image.PreserveAspectFit
        }

        // Completion check badge on the ring's lower-right shoulder.
        Rectangle {
            visible: root.stage === "success"
            width: 34; height: 34; radius: 17
            color: root.dark ? "#0D1512" : "#FFFFFF"
            border.width: 1.5
            border.color: root.success
            anchors.right: parent.right
            anchors.rightMargin: 16
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 30
            opacity: visible ? 1 : 0
            scale: visible ? 1 : 0.6
            Behavior on opacity { NumberAnimation { duration: 220 } }
            Behavior on scale { NumberAnimation { duration: 300; easing.type: Easing.OutBack } }
            Text {
                anchors.centerIn: parent
                text: "✓"
                color: root.success
                font.family: "Adwaita Sans"
                font.pixelSize: 16
                font.weight: Font.Bold
            }
        }
    }

    // ── Stage area ──────────────────────────────────────────────────────
    Item {
        id: stageHost
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: halo.bottom
        anchors.bottom: parent.bottom
        anchors.topMargin: 26
        anchors.leftMargin: 60
        anchors.rightMargin: 60
        anchors.bottomMargin: 26

        // ── 1. Review ───────────────────────────────────────────────────
        Item {
            id: reviewStage
            anchors.fill: parent
            enabled: root.stage === "review"
            opacity: root.stage === "review" ? 1 : 0
            visible: opacity > 0.01
            transform: Translate { y: root.stage === "review" ? 0 : 8
                Behavior on y { NumberAnimation { duration: 260; easing.type: Easing.OutCubic } } }
            Behavior on opacity { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }

            Column {
                width: parent.width
                anchors.top: parent.top
                spacing: 0

                Text {
                    width: parent.width
                    text: "Lumen"
                    color: root.text
                    horizontalAlignment: Text.AlignHCenter
                    font.family: "Adwaita Sans"
                    font.pixelSize: 38
                    font.weight: Font.DemiBold
                    font.letterSpacing: -0.9
                }
                Item { width: 1; height: 9 }
                Text {
                    width: parent.width
                    text: "Version 2.4.1  ·  AppImage  ·  128.6 MB"
                    color: root.textSecondary
                    horizontalAlignment: Text.AlignHCenter
                    font.family: "Adwaita Sans"
                    font.pixelSize: 14
                    font.weight: Font.Medium
                }
                Item { width: 1; height: 14 }
                Text {
                    width: Math.min(parent.width, 430)
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: "Precision photo editor for RAW workflows, layered compositing, and color-critical export."
                    color: root.textSecondary
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                    lineHeight: 1.42
                    font.family: "Adwaita Sans"
                    font.pixelSize: 14
                }
                Item { width: 1; height: 18 }
                Row {
                    anchors.horizontalCenter: parent.horizontalCenter
                    spacing: 8
                    Rectangle {
                        width: 5; height: 5; radius: 2.5
                        color: root.warning
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Text {
                        text: "Publisher not verified — install only from sources you trust."
                        color: root.textSecondary
                        font.family: "Adwaita Sans"
                        font.pixelSize: 12
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }
                Item { width: 1; height: 16 }

                // Centered disclosure
                Item {
                    id: disclosure
                    width: parent.width
                    height: 30
                    activeFocusOnTab: true
                    Rectangle {
                        anchors.centerIn: parent
                        width: discloseRow.implicitWidth + 22
                        height: 30
                        radius: 15
                        color: discloseMouse.containsMouse ? root.ghostHover : "transparent"
                        Behavior on color { ColorAnimation { duration: 120 } }
                    }
                    Rectangle {
                        visible: disclosure.activeFocus
                        anchors.centerIn: parent
                        width: discloseRow.implicitWidth + 28
                        height: 36
                        radius: 18
                        color: "transparent"
                        border.width: 1.5
                        border.color: root.focusRing
                    }
                    Row {
                        id: discloseRow
                        anchors.centerIn: parent
                        spacing: 7
                        Text {
                            text: "Advanced details"
                            color: root.textSecondary
                            font.family: "Adwaita Sans"
                            font.pixelSize: 12
                            font.weight: Font.Medium
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Text {
                            text: root.techOpen ? "▴" : "▾"
                            color: root.textSecondary
                            font.family: "Adwaita Sans"
                            font.pixelSize: 10
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }
                    MouseArea {
                        id: discloseMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            disclosure.forceActiveFocus()
                            root.techOpen = !root.techOpen
                        }
                    }
                    Keys.onReturnPressed: root.techOpen = !root.techOpen
                    Keys.onEnterPressed: root.techOpen = !root.techOpen
                    Keys.onSpacePressed: root.techOpen = !root.techOpen
                    Accessible.role: Accessible.Button
                    Accessible.name: "Advanced details"
                    Accessible.checkable: true
                    Accessible.checked: root.techOpen
                }
                Item {
                    width: Math.min(parent.width, 460)
                    anchors.horizontalCenter: parent.horizontalCenter
                    clip: true
                    height: root.techOpen ? techText.implicitHeight + 24 : 0
                    opacity: root.techOpen ? 1 : 0
                    Behavior on height { NumberAnimation { duration: 230; easing.type: Easing.OutCubic } }
                    Behavior on opacity { NumberAnimation { duration: 170 } }
                    Rectangle {
                        anchors.fill: parent
                        anchors.topMargin: 8
                        radius: 10
                        color: root.insetBg
                    }
                    Text {
                        id: techText
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.topMargin: 20
                        anchors.leftMargin: 14
                        anchors.rightMargin: 14
                        text: "path      ~/Downloads/Lumen-2.4.1.AppImage\n"
                            + "target    Installs for this account only\n"
                            + "strategy  Direct FUSE launch (detected)\n"
                            + "signature Publisher unverified"
                        color: root.textSecondary
                        wrapMode: Text.Wrap
                        lineHeight: 1.45
                        font.family: "Adwaita Mono"
                        font.pixelSize: 11
                    }
                }
            }

            // Stacked primary action, anchored low in the tall frame.
            Column {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                spacing: 0

                PillB {
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: Math.min(parent.width, 300)
                    label: "Install Lumen"
                    primary: true
                    accentColor: root.accent
                    accentHover: root.accentHover
                    accentPressed: root.accentPressed
                    accentInkColor: root.accentInk
                    ringColor: root.focusRing
                    initiallyFocused: !root.snapshotMode && root.stage === "review"
                    onClicked: root.stage = "installing"
                }
                Item { width: 1; height: 12 }
                Row {
                    anchors.horizontalCenter: parent.horizontalCenter
                    spacing: 6
                    QuietLinkB {
                        label: root.launchFlash ? "Launch requested — demo only" : "Cancel"
                        fg: root.launchFlash ? root.success : root.textSecondary
                        hoverBg: root.ghostHover
                        ringColor: root.focusRing
                        onClicked: { /* demo window stays open on cancel */ }
                    }
                    Text {
                        text: "·"
                        color: root.textTertiary
                        font.family: "Adwaita Sans"
                        font.pixelSize: 12
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    QuietLinkB {
                        label: "Application Diagnostics"
                        fg: root.textSecondary
                        hoverBg: root.ghostHover
                        ringColor: root.focusRing
                    }
                }
            }
        }

        // ── 2. Installing ───────────────────────────────────────────────
        Item {
            id: installingStage
            anchors.fill: parent
            enabled: root.stage === "installing"
            opacity: root.stage === "installing" ? 1 : 0
            visible: opacity > 0.01
            transform: Translate { y: root.stage === "installing" ? 0 : 8
                Behavior on y { NumberAnimation { duration: 260; easing.type: Easing.OutCubic } } }
            Behavior on opacity { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }

            Column {
                width: parent.width
                anchors.top: parent.top
                spacing: 0

                Text {
                    width: parent.width
                    text: "INSTALLING"
                    color: root.accent
                    horizontalAlignment: Text.AlignHCenter
                    font.family: "Adwaita Sans"
                    font.pixelSize: 10
                    font.weight: Font.DemiBold
                    font.letterSpacing: 1.7
                }
                Item { width: 1; height: 10 }
                Text {
                    width: parent.width
                    text: root.stepPercent() + "%"
                    color: root.text
                    horizontalAlignment: Text.AlignHCenter
                    font.family: "Adwaita Sans"
                    font.pixelSize: 40
                    font.weight: Font.DemiBold
                    font.letterSpacing: -1.2
                }
                Item { width: 1; height: 2 }
                Text {
                    width: parent.width
                    text: root.steps[root.currentStep].label === "Copying"
                          ? "Copying application files"
                          : (root.steps[root.currentStep].label === "Launcher"
                             ? "Registering launcher" : "Preparing application")
                    color: root.text
                    horizontalAlignment: Text.AlignHCenter
                    font.family: "Adwaita Sans"
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                }
                Item { width: 1; height: 4 }
                Text {
                    width: parent.width
                    text: root.currentDetail
                    color: root.textTertiary
                    horizontalAlignment: Text.AlignHCenter
                    font.family: "Adwaita Sans"
                    font.pixelSize: 12
                }
                Item { width: 1; height: 22 }

                // Horizontal stepper — compact, centered.
                Row {
                    anchors.horizontalCenter: parent.horizontalCenter
                    spacing: 0
                    Repeater {
                        model: root.steps
                        delegate: Row {
                            id: stepDel
                            spacing: 0
                            readonly property bool done: index < root.currentStep || root.progress >= 1
                            readonly property bool active: index === root.currentStep && root.progress < 1
                            Row {
                                spacing: 6
                                anchors.verticalCenter: parent.verticalCenter
                                Item {
                                    width: 12; height: 12
                                    anchors.verticalCenter: parent.verticalCenter
                                    Rectangle {
                                        anchors.centerIn: parent
                                        width: 12; height: 12; radius: 6
                                        color: stepDel.done ? Qt.rgba(root.success.r, root.success.g, root.success.b, 0.18)
                                             : (stepDel.active ? Qt.rgba(root.accent.r, root.accent.g, root.accent.b, 0.2)
                                                               : "transparent")
                                        border.width: stepDel.done || stepDel.active ? 0 : 1
                                        border.color: root.hairline
                                        Behavior on color { ColorAnimation { duration: 180 } }
                                        Text {
                                            anchors.centerIn: parent
                                            visible: stepDel.done
                                            text: "✓"
                                            color: root.success
                                            font.family: "Adwaita Sans"
                                            font.pixelSize: 8
                                            font.weight: Font.Bold
                                        }
                                        Rectangle {
                                            anchors.centerIn: parent
                                            visible: stepDel.active
                                            width: 5; height: 5; radius: 2.5
                                            color: root.accent
                                        }
                                    }
                                }
                                Text {
                                    text: modelData.label
                                    color: stepDel.active ? root.text
                                         : (stepDel.done ? root.textSecondary : root.textTertiary)
                                    font.family: "Adwaita Sans"
                                    font.pixelSize: 11
                                    font.weight: stepDel.active ? Font.DemiBold : Font.Normal
                                    anchors.verticalCenter: parent.verticalCenter
                                    Behavior on color { ColorAnimation { duration: 180 } }
                                }
                            }
                            Rectangle {
                                visible: index < root.steps.length - 1
                                width: 1; height: 1
                                color: root.hairline
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Item {
                                visible: index < root.steps.length - 1
                                width: 24; height: 1
                                Rectangle {
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: parent.width; height: 1
                                    color: root.hairline
                                }
                            }
                        }
                    }
                }
            }

            Column {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                spacing: 0
                Text {
                    width: parent.width
                    text: "Safe to cancel — partial files are removed."
                    color: root.textTertiary
                    horizontalAlignment: Text.AlignHCenter
                    font.family: "Adwaita Sans"
                    font.pixelSize: 12
                }
                Item { width: 1; height: 12 }
                PillB {
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: Math.min(parent.width, 240)
                    label: "Cancel installation"
                    primary: false
                    fgColor: root.text
                    ghostHover: root.ghostHover
                    ghostBorder: root.ghostBorder
                    ringColor: root.focusRing
                    initiallyFocused: !root.snapshotMode && root.stage === "installing"
                    onClicked: {
                        root.progress = 0
                        root.stage = "review"
                    }
                }
            }
        }

        // ── 3. Success ──────────────────────────────────────────────────
        Item {
            id: successStage
            anchors.fill: parent
            enabled: root.stage === "success"
            opacity: root.stage === "success" ? 1 : 0
            visible: opacity > 0.01
            transform: Translate { y: root.stage === "success" ? 0 : 8
                Behavior on y { NumberAnimation { duration: 260; easing.type: Easing.OutCubic } } }
            Behavior on opacity { NumberAnimation { duration: 240; easing.type: Easing.OutCubic } }

            Column {
                width: parent.width
                anchors.top: parent.top
                spacing: 0
                Item { width: 1; height: 8 }
                Text {
                    width: parent.width
                    text: "INSTALLED & VERIFIED"
                    color: root.success
                    horizontalAlignment: Text.AlignHCenter
                    font.family: "Adwaita Sans"
                    font.pixelSize: 10
                    font.weight: Font.DemiBold
                    font.letterSpacing: 1.7
                }
                Item { width: 1; height: 12 }
                Text {
                    width: parent.width
                    text: "Lumen is ready."
                    color: root.text
                    horizontalAlignment: Text.AlignHCenter
                    font.family: "Adwaita Sans"
                    font.pixelSize: 34
                    font.weight: Font.DemiBold
                    font.letterSpacing: -0.8
                }
                Item { width: 1; height: 12 }
                Text {
                    width: Math.min(parent.width, 420)
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: "Installed and verified. Open it now, or find it anytime in your applications menu."
                    color: root.textSecondary
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                    lineHeight: 1.42
                    font.family: "Adwaita Sans"
                    font.pixelSize: 14
                }
                Item { width: 1; height: 22 }
                Row {
                    anchors.horizontalCenter: parent.horizontalCenter
                    spacing: 22
                    Repeater {
                        model: ["Application files", "Desktop launcher", "Version 2.4.1"]
                        delegate: Row {
                            spacing: 6
                            Text {
                                text: "✓"
                                color: root.success
                                font.family: "Adwaita Sans"
                                font.pixelSize: 11
                                font.weight: Font.Bold
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Text {
                                text: modelData
                                color: root.textSecondary
                                font.family: "Adwaita Sans"
                                font.pixelSize: 12
                                anchors.verticalCenter: parent.verticalCenter
                            }
                        }
                    }
                }
            }

            Column {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                spacing: 0
                PillB {
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: Math.min(parent.width, 300)
                    label: "Open Lumen"
                    primary: true
                    accentColor: root.accent
                    accentHover: root.accentHover
                    accentPressed: root.accentPressed
                    accentInkColor: root.accentInk
                    ringColor: root.focusRing
                    initiallyFocused: !root.snapshotMode && root.stage === "success"
                    onClicked: {
                        root.launchFlash = true
                        flashTimer.restart()
                    }
                }
                Item { width: 1; height: 12 }
                Row {
                    anchors.horizontalCenter: parent.horizontalCenter
                    spacing: 6
                    QuietLinkB {
                        label: "Done"
                        fg: root.textSecondary
                        hoverBg: root.ghostHover
                        ringColor: root.focusRing
                        onClicked: root.stage = "review"
                    }
                    Text {
                        text: "·"
                        color: root.textTertiary
                        font.family: "Adwaita Sans"
                        font.pixelSize: 12
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    QuietLinkB {
                        label: "Application Diagnostics"
                        fg: root.textSecondary
                        hoverBg: root.ghostHover
                        ringColor: root.focusRing
                    }
                }
            }
        }

        // ── 4. Failure ──────────────────────────────────────────────────
        Item {
            id: failureStage
            anchors.fill: parent
            enabled: root.stage === "failure"
            opacity: root.stage === "failure" ? 1 : 0
            visible: opacity > 0.01
            transform: Translate { y: root.stage === "failure" ? 0 : 8
                Behavior on y { NumberAnimation { duration: 260; easing.type: Easing.OutCubic } } }
            Behavior on opacity { NumberAnimation { duration: 240; easing.type: Easing.OutCubic } }

            Column {
                width: parent.width
                anchors.top: parent.top
                spacing: 0
                Item { width: 1; height: 8 }
                Text {
                    width: parent.width
                    text: "INSTALLATION STOPPED"
                    color: root.danger
                    horizontalAlignment: Text.AlignHCenter
                    font.family: "Adwaita Sans"
                    font.pixelSize: 10
                    font.weight: Font.DemiBold
                    font.letterSpacing: 1.7
                }
                Item { width: 1; height: 12 }
                Text {
                    width: parent.width
                    text: "Lumen wasn’t installed."
                    color: root.text
                    horizontalAlignment: Text.AlignHCenter
                    font.family: "Adwaita Sans"
                    font.pixelSize: 32
                    font.weight: Font.DemiBold
                    font.letterSpacing: -0.7
                }
                Item { width: 1; height: 12 }
                Text {
                    width: Math.min(parent.width, 430)
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: "AppInstall couldn’t finish copying application files. No partial installation was kept on your system."
                    color: root.textSecondary
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                    lineHeight: 1.42
                    font.family: "Adwaita Sans"
                    font.pixelSize: 14
                }
                Item { width: 1; height: 18 }
                Item {
                    id: failDisclosure
                    width: parent.width
                    height: 30
                    activeFocusOnTab: true
                    Rectangle {
                        anchors.centerIn: parent
                        width: failRow.implicitWidth + 22
                        height: 30
                        radius: 15
                        color: failMouse.containsMouse ? root.ghostHover : "transparent"
                        Behavior on color { ColorAnimation { duration: 120 } }
                    }
                    Rectangle {
                        visible: failDisclosure.activeFocus
                        anchors.centerIn: parent
                        width: failRow.implicitWidth + 28
                        height: 36
                        radius: 18
                        color: "transparent"
                        border.width: 1.5
                        border.color: root.focusRing
                    }
                    Row {
                        id: failRow
                        anchors.centerIn: parent
                        spacing: 7
                        Text {
                            text: "Technical details"
                            color: root.textSecondary
                            font.family: "Adwaita Sans"
                            font.pixelSize: 12
                            font.weight: Font.Medium
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Text {
                            text: root.failTechOpen ? "▴" : "▾"
                            color: root.textSecondary
                            font.family: "Adwaita Sans"
                            font.pixelSize: 10
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }
                    MouseArea {
                        id: failMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            failDisclosure.forceActiveFocus()
                            root.failTechOpen = !root.failTechOpen
                        }
                    }
                    Keys.onReturnPressed: root.failTechOpen = !root.failTechOpen
                    Keys.onEnterPressed: root.failTechOpen = !root.failTechOpen
                    Keys.onSpacePressed: root.failTechOpen = !root.failTechOpen
                    Accessible.role: Accessible.Button
                    Accessible.name: "Technical details"
                    Accessible.checkable: true
                    Accessible.checked: root.failTechOpen
                }
                Item {
                    width: Math.min(parent.width, 460)
                    anchors.horizontalCenter: parent.horizontalCenter
                    clip: true
                    height: root.failTechOpen ? failText.implicitHeight + 24 : 0
                    opacity: root.failTechOpen ? 1 : 0
                    Behavior on height { NumberAnimation { duration: 230; easing.type: Easing.OutCubic } }
                    Behavior on opacity { NumberAnimation { duration: 170 } }
                    Rectangle {
                        anchors.fill: parent
                        anchors.topMargin: 8
                        radius: 10
                        color: root.insetBg
                    }
                    Text {
                        id: failText
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.topMargin: 20
                        anchors.leftMargin: 14
                        anchors.rightMargin: 14
                        text: "stage     copy application files\n"
                            + "error     input/output error while writing\n"
                            + "cleanup   no partial installation kept\n"
                            + "log       ~/.local/state/appinstall/last-install.log"
                        color: root.textSecondary
                        wrapMode: Text.Wrap
                        lineHeight: 1.45
                        font.family: "Adwaita Mono"
                        font.pixelSize: 11
                    }
                }
            }

            Column {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                spacing: 0
                PillB {
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: Math.min(parent.width, 300)
                    label: "Try again"
                    primary: true
                    accentColor: root.accent
                    accentHover: root.accentHover
                    accentPressed: root.accentPressed
                    accentInkColor: root.accentInk
                    ringColor: root.focusRing
                    initiallyFocused: !root.snapshotMode && root.stage === "failure"
                    onClicked: root.stage = "installing"
                }
                Item { width: 1; height: 12 }
                Row {
                    anchors.horizontalCenter: parent.horizontalCenter
                    spacing: 6
                    QuietLinkB {
                        label: "Done"
                        fg: root.textSecondary
                        hoverBg: root.ghostHover
                        ringColor: root.focusRing
                        onClicked: root.stage = "review"
                    }
                    Text {
                        text: "·"
                        color: root.textTertiary
                        font.family: "Adwaita Sans"
                        font.pixelSize: 12
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    QuietLinkB {
                        label: "Application Diagnostics"
                        fg: root.textSecondary
                        hoverBg: root.ghostHover
                        ringColor: root.focusRing
                    }
                }
            }
        }
    }

    // ── Custom controls ────────────────────────────────────────────────
    component PillB: Rectangle {
        id: pill
        property string label: ""
        property bool primary: true
        property bool initiallyFocused: false
        property color accentColor: "#EAA65E"
        property color accentHover: "#F3B673"
        property color accentPressed: "#DB9750"
        property color accentInkColor: "#1A130B"
        property color fgColor: "#F6F5F1"
        property color ghostHover: "#1A1D22"
        property color ghostBorder: "#2D3138"
        property color ringColor: "#FFD7A3"
        signal clicked()

        activeFocusOnTab: true
        focus: initiallyFocused
        height: 46
        radius: 23
        color: {
            if (!enabled) return Qt.rgba(fgColor.r, fgColor.g, fgColor.b, 0.15)
            if (primary) return mouse.pressed ? accentPressed : (mouse.containsMouse ? accentHover : accentColor)
            return mouse.pressed ? Qt.rgba(fgColor.r, fgColor.g, fgColor.b, 0.10)
                 : (mouse.containsMouse ? ghostHover : "transparent")
        }
        border.width: primary ? 0 : 1
        border.color: ghostBorder
        scale: mouse.pressed ? 0.98 : 1.0
        Behavior on scale { NumberAnimation { duration: 90; easing.type: Easing.OutCubic } }
        Behavior on color { ColorAnimation { duration: 130; easing.type: Easing.OutCubic } }

        Rectangle {
            visible: pill.activeFocus
            anchors.fill: parent
            anchors.margins: -4
            radius: pill.radius + 4
            color: "transparent"
            border.width: 1.5
            border.color: pill.ringColor
            opacity: 0.95
        }
        Text {
            anchors.centerIn: parent
            text: pill.label
            color: pill.primary ? pill.accentInkColor : pill.fgColor
            font.family: "Adwaita Sans"
            font.pixelSize: 14
            font.weight: Font.DemiBold
        }
        MouseArea {
            id: mouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: {
                pill.forceActiveFocus()
                pill.clicked()
            }
        }
        Keys.onReturnPressed: pill.clicked()
        Keys.onEnterPressed: pill.clicked()
        Keys.onSpacePressed: pill.clicked()
        Accessible.role: Accessible.Button
        Accessible.name: pill.label
        opacity: enabled ? 1 : 0.45
        Behavior on opacity { NumberAnimation { duration: 140 } }
    }

    component QuietLinkB: Rectangle {
        id: link
        property string label: ""
        property color fg: "#A2A7AF"
        property color hoverBg: "#1A1D22"
        property color ringColor: "#FFD7A3"
        signal clicked()
        activeFocusOnTab: true
        implicitWidth: linkText.implicitWidth + 16
        implicitHeight: 28
        radius: 14
        color: linkMouse.containsMouse ? hoverBg : "transparent"
        Behavior on color { ColorAnimation { duration: 120 } }

        Rectangle {
            visible: link.activeFocus
            anchors.fill: parent
            anchors.margins: -3
            radius: 17
            color: "transparent"
            border.width: 1.5
            border.color: link.ringColor
        }
        Text {
            id: linkText
            anchors.centerIn: parent
            text: link.label
            color: link.fg
            font.family: "Adwaita Sans"
            font.pixelSize: 12
            font.weight: Font.Medium
        }
        MouseArea {
            id: linkMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: {
                link.forceActiveFocus()
                link.clicked()
            }
        }
        Keys.onReturnPressed: link.clicked()
        Keys.onEnterPressed: link.clicked()
        Keys.onSpacePressed: link.clicked()
        Accessible.role: Accessible.Button
        Accessible.name: link.label
    }
}
