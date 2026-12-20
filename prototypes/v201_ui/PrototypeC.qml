import QtQuick

// PROTOTYPE C — Studio Canvas (throwaway, not production code)
// Question: does a wide "poster + control deck" composition — app identity
// staged above, a tonal deck of controls below that expands upward for
// technical detail — feel like a modern creative tool rather than a dialog?
Item {
    id: root
    property bool dark: true
    property bool snapshotMode: false
    property string stage: "review"   // review | installing | success | failure
    property real progress: 0.0
    property bool techOpen: false
    property bool failTechOpen: false
    property bool launchFlash: false

    // Palette — cool graphite canvas with an elevated control deck.
    readonly property color canvas: dark ? "#090A0D" : "#F3F2EE"
    readonly property color canvasGlow: dark ? "#15171C" : "#FBF9F4"
    readonly property color deck: dark ? "#101216" : "#FCFBF8"
    readonly property color deckEdge: dark ? "#1E2127" : "#DCD8CF"
    readonly property color deckShadow: dark ? "#050607" : "#C9C4B9"
    readonly property color text: dark ? "#F5F4F0" : "#17191C"
    readonly property color textSecondary: dark ? "#A2A7AF" : "#5B6067"
    readonly property color textTertiary: dark ? "#7B818A" : "#666B72"
    readonly property color hairline: dark ? "#24282E" : "#DDD9D0"
    readonly property color insetBg: dark ? "#16191E" : "#EFECE5"
    readonly property color ghostHover: dark ? "#1B1F25" : "#E9E6DE"
    readonly property color ghostBorder: dark ? "#2E333B" : "#CEC9C0"
    readonly property color track: dark ? "#20242B" : "#E0DCD3"
    readonly property color accent: dark ? "#E9A65E" : "#B5621C"
    readonly property color accentHover: dark ? "#F2B673" : "#C57229"
    readonly property color accentPressed: dark ? "#D9964F" : "#A35716"
    readonly property color accentInk: dark ? "#1A130B" : "#FFF9F2"
    readonly property color glowColor: dark ? "#F3A756" : "#E5964A"
    readonly property color warning: dark ? "#E8B16A" : "#9B5B16"
    readonly property color success: dark ? "#7CD9B2" : "#137A5A"
    readonly property color danger: dark ? "#F18C7C" : "#B33A2B"
    readonly property color focusRing: dark ? "#FFD7A3" : "#8A4A0E"

    readonly property var steps: [
        { "label": "Verifying package", "short": "Verifying", "detail": "Format & local file", "at": 0.12 },
        { "label": "Preparing application", "short": "Preparing", "detail": "Install location", "at": 0.28 },
        { "label": "Copying files", "short": "Copying", "detail": "128.6 MB", "at": 0.88 },
        { "label": "Registering launcher", "short": "Launcher", "detail": "Menu entry", "at": 1.0 }
    ]

    function stepDone(index) {
        return progress >= steps[index].at
    }
    function stepActive(index) {
        var start = index === 0 ? 0 : steps[index - 1].at
        return progress >= start && progress < steps[index].at
    }
    function stepPercent() {
        return Math.max(0, Math.min(100, Math.round(progress * 100)))
    }
    function stepFraction(index) {
        var start = index === 0 ? 0 : steps[index - 1].at
        if (progress >= steps[index].at) return 1
        if (progress <= start) return 0
        return (progress - start) / (steps[index].at - start)
    }
    function safeProgress() {
        return Math.max(0, Math.min(1, progress))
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
        if (stage === "failure") {
            techOpen = false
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
            root.progress = Math.min(1, root.progress + 0.013 + 0.004 * Math.sin(root.progress * 17))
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

    // ── Canvas background + hero ───────────────────────────────────────
    Rectangle {
        anchors.fill: parent
        color: root.canvas
        Behavior on color { ColorAnimation { duration: 220 } }
    }
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0.0; color: root.canvasGlow }
            GradientStop { position: 0.55; color: "transparent" }
            GradientStop { position: 1.0; color: "transparent" }
        }
    }

    // Top strip: wordmark left, quiet version marker right.
    Item {
        id: topStrip
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: 54
        Text {
            anchors.left: parent.left
            anchors.leftMargin: 40
            anchors.verticalCenter: parent.verticalCenter
            text: "APPINSTALL"
            color: root.textTertiary
            font.family: "Adwaita Sans"
            font.pixelSize: 10
            font.weight: Font.DemiBold
            font.letterSpacing: 1.9
        }
        Text {
            anchors.right: parent.right
            anchors.rightMargin: 40
            anchors.verticalCenter: parent.verticalCenter
            text: "VERSION 2.4.1"
            color: root.textTertiary
            font.family: "Adwaita Sans"
            font.pixelSize: 10
            font.weight: Font.DemiBold
            font.letterSpacing: 1.5
        }
    }

    // Hero: oversized artwork left, identity typography beside it.
    Item {
        id: hero
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: topStrip.bottom
        anchors.bottom: parent.bottom
        clip: true

        Glow {
            x: 54 - (520 - 200) / 2
            y: 44 - (520 - 210) / 2
            width: 520
            height: 520
            glowColor: root.glowColor
            intensity: root.stage === "success" ? 0.3
                     : (root.stage === "failure" ? 0.16 : 0.26)
            falloff: 0.6
            Behavior on intensity { NumberAnimation { duration: 420; easing.type: Easing.OutCubic } }
        }

        Image {
            id: heroArt
            x: 72
            y: 42
            width: 204
            height: 204
            source: "assets/lumen.png"
            sourceSize: Qt.size(408, 408)
            smooth: true
            fillMode: Image.PreserveAspectFit
            scale: root.stage === "installing" ? 0.945 : 1.0
            opacity: root.stage === "failure" ? 0.74 : 1.0
            Behavior on scale { NumberAnimation { duration: 520; easing.type: Easing.OutCubic } }
            Behavior on opacity { NumberAnimation { duration: 320; easing.type: Easing.OutCubic } }
        }

        Column {
            x: 318
            y: 60
            width: Math.min(parent.width - 318 - 60, 520)
            spacing: 0

            Row {
                spacing: 8
                Rectangle {
                    width: 6; height: 6; radius: 3
                    color: root.stage === "success" ? root.success
                         : (root.stage === "failure" ? root.danger
                            : (root.stage === "installing" ? root.accent : root.accent))
                    anchors.verticalCenter: parent.verticalCenter
                    Behavior on color { ColorAnimation { duration: 220 } }
                }
                Text {
                    text: root.stage === "success" ? "INSTALLED & VERIFIED"
                        : (root.stage === "failure" ? "INSTALLATION STOPPED"
                           : (root.stage === "installing" ? "INSTALLING APPLICATION" : "READY TO INSTALL"))
                    color: root.stage === "success" ? root.success
                         : (root.stage === "failure" ? root.danger : root.textSecondary)
                    font.family: "Adwaita Sans"
                    font.pixelSize: 10
                    font.weight: Font.DemiBold
                    font.letterSpacing: 1.7
                    anchors.verticalCenter: parent.verticalCenter
                    Behavior on color { ColorAnimation { duration: 220 } }
                }
            }
            Item { width: 1; height: 16 }
            Text {
                width: parent.width
                text: "Lumen"
                color: root.text
                font.family: "Adwaita Sans"
                font.pixelSize: 52
                font.weight: Font.DemiBold
                font.letterSpacing: -1.7
                wrapMode: Text.NoWrap
            }
            Item { width: 1; height: 10 }
            Text {
                width: Math.min(parent.width, 430)
                text: "Precision photo editor for RAW workflows, layered compositing, and color-critical export."
                color: root.textSecondary
                wrapMode: Text.Wrap
                lineHeight: 1.42
                font.family: "Adwaita Sans"
                font.pixelSize: 15
            }
            Item { width: 1; height: 22 }
            Row {
                spacing: 22
                Repeater {
                    model: [
                        { "k": "FORMAT", "v": "AppImage" },
                        { "k": "SIZE", "v": "128.6 MB" },
                        { "k": "VERSION", "v": "2.4.1" }
                    ]
                    delegate: Row {
                        spacing: 22
                        Column {
                            spacing: 4
                            Text {
                                text: modelData.k
                                color: root.textTertiary
                                font.family: "Adwaita Sans"
                                font.pixelSize: 9
                                font.weight: Font.DemiBold
                                font.letterSpacing: 1.4
                            }
                            Text {
                                text: modelData.v
                                color: root.text
                                font.family: "Adwaita Sans"
                                font.pixelSize: 13
                                font.weight: Font.Medium
                            }
                        }
                        Rectangle {
                            visible: index < 2
                            width: 1; height: 28
                            color: root.hairline
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }
                }
            }
        }
    }

    // ── Control deck (rises upward when technical details expand) ──────
    Rectangle {
        id: deck
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        readonly property real techExtra: (root.techOpen && root.stage === "review" ? techText.implicitHeight + 32 : 0)
                                          + (root.failTechOpen && root.stage === "failure" ? failText.implicitHeight + 32 : 0)
        height: 232 + techExtra
        color: root.deck
        Behavior on color { ColorAnimation { duration: 220 } }
        Behavior on height { NumberAnimation { duration: 260; easing.type: Easing.OutCubic } }

        // Soft lift above the canvas edge.
        Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.top
            height: 18
            gradient: Gradient {
                GradientStop { position: 0.0; color: "transparent" }
                GradientStop { position: 1.0; color: Qt.rgba(root.deckShadow.r, root.deckShadow.g, root.deckShadow.b, root.dark ? 0.5 : 0.22) }
            }
        }
        Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            height: 1
            color: root.deckEdge
        }

        // Installing: hairline progress riding the deck's top edge.
        Rectangle {
            anchors.left: parent.left
            anchors.top: parent.top
            height: 2
            width: parent.width * (root.stage === "installing" ? root.safeProgress()
                                  : (root.stage === "success" ? 1 : 0))
            color: root.stage === "success" ? root.success : root.accent
            visible: root.stage === "installing" || root.stage === "success"
            Behavior on width { NumberAnimation { duration: 170; easing.type: Easing.OutCubic } }
            Behavior on color { ColorAnimation { duration: 220 } }
        }

        // ── 1. Review deck ──────────────────────────────────────────────
        Item {
            id: reviewDeck
            anchors.fill: parent
            anchors.leftMargin: 40
            anchors.rightMargin: 40
            enabled: root.stage === "review"
            opacity: root.stage === "review" ? 1 : 0
            visible: opacity > 0.01
            Behavior on opacity { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }

            Column {
                anchors.left: parent.left
                anchors.top: parent.top
                anchors.topMargin: 26
                width: parent.width - 340
                spacing: 0

                Text {
                    width: parent.width
                    text: "Add Lumen to your applications."
                    color: root.text
                    wrapMode: Text.NoWrap
                    elide: Text.ElideRight
                    font.family: "Adwaita Sans"
                    font.pixelSize: 23
                    font.weight: Font.DemiBold
                    font.letterSpacing: -0.4
                }
                Item { width: 1; height: 8 }
                Text {
                    width: parent.width
                    text: "Installs for this account and adds a launcher to your applications menu."
                    color: root.textSecondary
                    wrapMode: Text.Wrap
                    lineHeight: 1.36
                    font.family: "Adwaita Sans"
                    font.pixelSize: 13
                }
                Item { width: 1; height: 16 }

                Row {
                    width: parent.width
                    spacing: 11
                    Rectangle {
                        width: 2
                        height: warningCol.implicitHeight + 2
                        radius: 1
                        color: root.warning
                        anchors.top: parent.top
                        anchors.topMargin: -1
                    }
                    Column {
                        id: warningCol
                        width: parent.width - 13
                        spacing: 2
                        Text {
                            width: parent.width
                            text: "Only install applications from sources you trust."
                            color: root.text
                            wrapMode: Text.Wrap
                            font.family: "Adwaita Sans"
                            font.pixelSize: 12
                            font.weight: Font.DemiBold
                        }
                        Text {
                            width: parent.width
                            text: "AppInstall has not verified this publisher."
                            color: root.textSecondary
                            wrapMode: Text.Wrap
                            font.family: "Adwaita Sans"
                            font.pixelSize: 12
                        }
                    }
                }
                Item { width: 1; height: 12 }

                Item {
                    id: disclosure
                    width: parent.width
                    height: 30
                    activeFocusOnTab: true
                    Rectangle {
                        anchors.fill: parent
                        anchors.leftMargin: -8
                        anchors.rightMargin: -8
                        radius: 7
                        color: disclosureMouse.containsMouse ? root.ghostHover : "transparent"
                        Behavior on color { ColorAnimation { duration: 120 } }
                    }
                    Rectangle {
                        visible: disclosure.activeFocus
                        anchors.fill: parent
                        anchors.leftMargin: -11
                        anchors.rightMargin: -11
                        anchors.topMargin: -3
                        anchors.bottomMargin: -3
                        radius: 9
                        color: "transparent"
                        border.width: 1.5
                        border.color: root.focusRing
                    }
                    Row {
                        anchors.left: parent.left
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 8
                        Text {
                            text: root.techOpen ? "▾" : "▸"
                            color: root.textSecondary
                            font.family: "Adwaita Sans"
                            font.pixelSize: 12
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Text {
                            text: "Advanced details"
                            color: root.textSecondary
                            font.family: "Adwaita Sans"
                            font.pixelSize: 12
                            font.weight: Font.Medium
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }
                    MouseArea {
                        id: disclosureMouse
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
                    width: parent.width
                    clip: true
                    height: root.techOpen ? techText.implicitHeight + 24 : 0
                    opacity: root.techOpen ? 1 : 0
                    Behavior on height { NumberAnimation { duration: 240; easing.type: Easing.OutCubic } }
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
                            + "target    ~/.local/bin/lumen\n"
                            + "strategy  Direct FUSE launch (detected) · Publisher unverified"
                        color: root.textSecondary
                        wrapMode: Text.Wrap
                        lineHeight: 1.45
                        font.family: "Adwaita Mono"
                        font.pixelSize: 11
                    }
                }
            }

            // Right-hand control column
            Item {
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                width: 300

                Column {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.topMargin: 32
                    spacing: 0

                    SummaryRowC {
                        width: parent.width
                        k: "DESTINATION"
                        v: "Applications · this account"
                        textColor: root.text
                        keyColor: root.textTertiary
                    }
                    Item { width: 1; height: 9 }
                    Rectangle { width: parent.width; height: 1; color: root.hairline }
                    Item { width: 1; height: 9 }
                    SummaryRowC {
                        width: parent.width
                        k: "LAUNCH"
                        v: "Direct FUSE"
                        textColor: root.text
                        keyColor: root.textTertiary
                    }
                }

                Column {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    anchors.bottomMargin: 24
                    spacing: 10
                    DeckButtonC {
                        width: parent.width
                        label: "Install Lumen"
                        hint: "↵"
                        primary: true
                        accentColor: root.accent
                        accentHover: root.accentHover
                        accentPressed: root.accentPressed
                        accentInkColor: root.accentInk
                        ringColor: root.focusRing
                        initiallyFocused: !root.snapshotMode && root.stage === "review"
                        onClicked: root.stage = "installing"
                    }
                    Item {
                        width: parent.width
                        height: 22
                        QuietLinkC {
                            anchors.left: parent.left
                            label: root.launchFlash ? "Launch requested — demo only" : "Cancel"
                            fg: root.launchFlash ? root.success : root.textSecondary
                            hoverBg: root.ghostHover
                            ringColor: root.focusRing
                            onClicked: { /* demo window stays open on cancel */ }
                        }
                        QuietLinkC {
                            anchors.right: parent.right
                            label: "Application Diagnostics"
                            fg: root.textSecondary
                            hoverBg: root.ghostHover
                            ringColor: root.focusRing
                        }
                    }
                }
            }
        }

        // ── 2. Installing deck ──────────────────────────────────────────
        Item {
            id: installingDeck
            anchors.fill: parent
            anchors.leftMargin: 40
            anchors.rightMargin: 40
            enabled: root.stage === "installing"
            opacity: root.stage === "installing" ? 1 : 0
            visible: opacity > 0.01
            Behavior on opacity { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }

            Column {
                anchors.left: parent.left
                anchors.top: parent.top
                anchors.topMargin: 28
                width: parent.width - 220
                spacing: 0
                Text {
                    width: parent.width
                    text: "Installing Lumen"
                    color: root.text
                    font.family: "Adwaita Sans"
                    font.pixelSize: 23
                    font.weight: Font.DemiBold
                    font.letterSpacing: -0.4
                }
                Item { width: 1; height: 6 }
                Text {
                    width: parent.width
                    text: {
                        for (var i = 0; i < root.steps.length; i++) {
                            if (root.stepActive(i)) return root.steps[i].label + " — " + root.steps[i].detail
                        }
                        return "Finalizing installation"
                    }
                    color: root.textSecondary
                    font.family: "Adwaita Sans"
                    font.pixelSize: 13
                }
                Item { width: 1; height: 22 }

                // Segmented step rail: each step owns a portion of the track.
                Row {
                    width: parent.width
                    spacing: 14
                    Repeater {
                        model: root.steps
                        delegate: Column {
                            id: seg
                            width: (parent.width - 3 * 14) / 4
                            spacing: 9
                            readonly property bool done: root.stepDone(index)
                            readonly property bool active: root.stepActive(index)
                            Rectangle {
                                width: parent.width
                                height: 3
                                radius: 1.5
                                color: root.track
                                Rectangle {
                                    height: parent.height
                                    radius: 1.5
                                    width: parent.width * root.stepFraction(index)
                                    color: seg.done ? root.success : root.accent
                                    Behavior on width { NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }
                                    Behavior on color { ColorAnimation { duration: 180 } }
                                }
                            }
                            Row {
                                spacing: 6
                                Text {
                                    text: (index + 1) + "  " + modelData.short
                                    color: seg.active ? root.text
                                         : (seg.done ? root.textSecondary : root.textTertiary)
                                    font.family: "Adwaita Sans"
                                    font.pixelSize: 12
                                    font.weight: seg.active ? Font.DemiBold : Font.Normal
                                    Behavior on color { ColorAnimation { duration: 180 } }
                                }
                                Text {
                                    visible: seg.done
                                    text: "✓"
                                    color: root.success
                                    font.family: "Adwaita Sans"
                                    font.pixelSize: 10
                                    font.weight: Font.Bold
                                }
                            }
                        }
                    }
                }
            }

            // Giant percent aligned right
            Text {
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.topMargin: 20
                text: root.stepPercent() + "%"
                color: root.accent
                font.family: "Adwaita Sans"
                font.pixelSize: 58
                font.weight: Font.DemiBold
                font.letterSpacing: -2.0
            }

            Column {
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                anchors.bottomMargin: 24
                width: 300
                spacing: 8
                DeckButtonC {
                    width: parent.width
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
                Text {
                    width: parent.width
                    text: "Safe to cancel — partial files are removed."
                    color: root.textTertiary
                    horizontalAlignment: Text.AlignHCenter
                    font.family: "Adwaita Sans"
                    font.pixelSize: 11
                }
            }
        }

        // ── 3. Success deck ─────────────────────────────────────────────
        Item {
            id: successDeck
            anchors.fill: parent
            anchors.leftMargin: 40
            anchors.rightMargin: 40
            enabled: root.stage === "success"
            opacity: root.stage === "success" ? 1 : 0
            visible: opacity > 0.01
            Behavior on opacity { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }

            Column {
                anchors.left: parent.left
                anchors.top: parent.top
                anchors.topMargin: 26
                width: parent.width - 340
                spacing: 0
                Text {
                    width: parent.width
                    text: "Lumen is ready."
                    color: root.text
                    font.family: "Adwaita Sans"
                    font.pixelSize: 23
                    font.weight: Font.DemiBold
                    font.letterSpacing: -0.4
                }
                Item { width: 1; height: 8 }
                Text {
                    width: parent.width
                    text: "Installed and verified. Open it now, or find it anytime in your applications menu."
                    color: root.textSecondary
                    wrapMode: Text.Wrap
                    lineHeight: 1.38
                    font.family: "Adwaita Sans"
                    font.pixelSize: 13
                }
                Item { width: 1; height: 20 }
                Row {
                    spacing: 24
                    Repeater {
                        model: ["Application files", "Desktop launcher", "Version 2.4.1"]
                        delegate: Row {
                            spacing: 7
                            Rectangle {
                                width: 16; height: 16; radius: 8
                                color: Qt.rgba(root.success.r, root.success.g, root.success.b, 0.16)
                                anchors.verticalCenter: parent.verticalCenter
                                Text {
                                    anchors.centerIn: parent
                                    text: "✓"
                                    color: root.success
                                    font.family: "Adwaita Sans"
                                    font.pixelSize: 9
                                    font.weight: Font.Bold
                                }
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

            Item {
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                width: 300
                Column {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.topMargin: 32
                    spacing: 0
                    SummaryRowC {
                        width: parent.width
                        k: "INSTALLED TO"
                        v: "Applications · this account"
                        textColor: root.text
                        keyColor: root.textTertiary
                    }
                    Item { width: 1; height: 9 }
                    Rectangle { width: parent.width; height: 1; color: root.hairline }
                    Item { width: 1; height: 9 }
                    SummaryRowC {
                        width: parent.width
                        k: "LAUNCHER"
                        v: "Lumen in applications"
                        textColor: root.text
                        keyColor: root.textTertiary
                    }
                }
                Column {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    anchors.bottomMargin: 24
                    spacing: 10
                    DeckButtonC {
                        width: parent.width
                        label: "Open Lumen"
                        hint: "↵"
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
                    Item {
                        width: parent.width
                        height: 22
                        QuietLinkC {
                            anchors.left: parent.left
                            label: "Done"
                            fg: root.textSecondary
                            hoverBg: root.ghostHover
                            ringColor: root.focusRing
                            onClicked: root.stage = "review"
                        }
                        QuietLinkC {
                            anchors.right: parent.right
                            label: "Application Diagnostics"
                            fg: root.textSecondary
                            hoverBg: root.ghostHover
                            ringColor: root.focusRing
                        }
                    }
                }
            }
        }

        // ── 4. Failure deck ─────────────────────────────────────────────
        Item {
            id: failureDeck
            anchors.fill: parent
            anchors.leftMargin: 40
            anchors.rightMargin: 40
            enabled: root.stage === "failure"
            opacity: root.stage === "failure" ? 1 : 0
            visible: opacity > 0.01
            Behavior on opacity { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }

            Column {
                anchors.left: parent.left
                anchors.top: parent.top
                anchors.topMargin: 28
                width: parent.width - 340
                spacing: 0
                Text {
                    width: parent.width
                    text: "Lumen wasn’t installed."
                    color: root.text
                    font.family: "Adwaita Sans"
                    font.pixelSize: 23
                    font.weight: Font.DemiBold
                    font.letterSpacing: -0.4
                }
                Item { width: 1; height: 8 }
                Text {
                    width: parent.width
                    text: "AppInstall couldn’t finish copying application files. No partial installation was kept on your system."
                    color: root.textSecondary
                    wrapMode: Text.Wrap
                    lineHeight: 1.38
                    font.family: "Adwaita Sans"
                    font.pixelSize: 13
                }
                Item { width: 1; height: 14 }
                Item {
                    id: failDisclosure
                    width: parent.width
                    height: 30
                    activeFocusOnTab: true
                    Rectangle {
                        anchors.fill: parent
                        anchors.leftMargin: -8
                        anchors.rightMargin: -8
                        radius: 7
                        color: failMouse.containsMouse ? root.ghostHover : "transparent"
                        Behavior on color { ColorAnimation { duration: 120 } }
                    }
                    Rectangle {
                        visible: failDisclosure.activeFocus
                        anchors.fill: parent
                        anchors.leftMargin: -11
                        anchors.rightMargin: -11
                        anchors.topMargin: -3
                        anchors.bottomMargin: -3
                        radius: 9
                        color: "transparent"
                        border.width: 1.5
                        border.color: root.focusRing
                    }
                    Row {
                        anchors.left: parent.left
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 8
                        Text {
                            text: root.failTechOpen ? "▾" : "▸"
                            color: root.textSecondary
                            font.family: "Adwaita Sans"
                            font.pixelSize: 12
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Text {
                            text: "Technical details"
                            color: root.textSecondary
                            font.family: "Adwaita Sans"
                            font.pixelSize: 12
                            font.weight: Font.Medium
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
                    width: parent.width
                    clip: true
                    height: root.failTechOpen ? failText.implicitHeight + 24 : 0
                    opacity: root.failTechOpen ? 1 : 0
                    Behavior on height { NumberAnimation { duration: 240; easing.type: Easing.OutCubic } }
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
                        text: "stage     copy application files · cleanup: no partial installation kept\n"
                            + "error     input/output error while writing\n"
                            + "log       ~/.local/state/appinstall/last-install.log"
                        color: root.textSecondary
                        wrapMode: Text.Wrap
                        lineHeight: 1.45
                        font.family: "Adwaita Mono"
                        font.pixelSize: 11
                    }
                }
            }

            Item {
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                width: 300
                Column {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.topMargin: 32
                    spacing: 0
                    SummaryRowC {
                        width: parent.width
                        k: "STAGE"
                        v: "Copying application files"
                        textColor: root.text
                        keyColor: root.textTertiary
                    }
                    Item { width: 1; height: 9 }
                    Rectangle { width: parent.width; height: 1; color: root.hairline }
                    Item { width: 1; height: 9 }
                    SummaryRowC {
                        width: parent.width
                        k: "CLEANUP"
                        v: "No partial files kept"
                        textColor: root.text
                        keyColor: root.textTertiary
                    }
                }
                Column {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    anchors.bottomMargin: 24
                    spacing: 10
                    DeckButtonC {
                        width: parent.width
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
                    Item {
                        width: parent.width
                        height: 22
                        QuietLinkC {
                            anchors.left: parent.left
                            label: "Done"
                            fg: root.textSecondary
                            hoverBg: root.ghostHover
                            ringColor: root.focusRing
                            onClicked: root.stage = "review"
                        }
                        QuietLinkC {
                            anchors.right: parent.right
                            label: "Application Diagnostics"
                            fg: root.textSecondary
                            hoverBg: root.ghostHover
                            ringColor: root.focusRing
                        }
                    }
                }
            }
        }
    }

    // ── Custom controls ────────────────────────────────────────────────
    component SummaryRowC: Item {
        id: srow
        property string k: ""
        property string v: ""
        property color textColor: "#F5F4F0"
        property color keyColor: "#6F757E"
        implicitHeight: 18
        Text {
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            text: srow.k
            color: srow.keyColor
            font.family: "Adwaita Sans"
            font.pixelSize: 10
            font.weight: Font.DemiBold
            font.letterSpacing: 1.3
        }
        Text {
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            text: srow.v
            color: srow.textColor
            font.family: "Adwaita Sans"
            font.pixelSize: 12
            font.weight: Font.Medium
        }
    }

    component DeckButtonC: Rectangle {
        id: btn
        property string label: ""
        property string hint: ""
        property bool primary: true
        property bool initiallyFocused: false
        property color accentColor: "#E9A65E"
        property color accentHover: "#F2B673"
        property color accentPressed: "#D9964F"
        property color accentInkColor: "#1A130B"
        property color fgColor: "#F5F4F0"
        property color ghostHover: "#1B1F25"
        property color ghostBorder: "#2E333B"
        property color ringColor: "#FFD7A3"
        signal clicked()

        activeFocusOnTab: true
        focus: initiallyFocused
        implicitHeight: 46
        radius: 10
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
            visible: btn.activeFocus
            anchors.fill: parent
            anchors.margins: -4
            radius: btn.radius + 4
            color: "transparent"
            border.width: 1.5
            border.color: btn.ringColor
            opacity: 0.95
        }
        Row {
            anchors.centerIn: parent
            spacing: 9
            Text {
                text: btn.label
                color: btn.primary ? btn.accentInkColor : btn.fgColor
                font.family: "Adwaita Sans"
                font.pixelSize: 14
                font.weight: Font.DemiBold
                anchors.verticalCenter: parent.verticalCenter
            }
            Rectangle {
                visible: btn.hint !== ""
                width: 20; height: 20; radius: 5
                color: btn.primary
                       ? Qt.rgba(btn.accentInkColor.r, btn.accentInkColor.g, btn.accentInkColor.b, 0.14)
                       : Qt.rgba(btn.fgColor.r, btn.fgColor.g, btn.fgColor.b, 0.08)
                anchors.verticalCenter: parent.verticalCenter
                Text {
                    anchors.centerIn: parent
                    text: btn.hint
                    color: btn.primary ? btn.accentInkColor : btn.fgColor
                    font.family: "Adwaita Sans"
                    font.pixelSize: 11
                    font.weight: Font.DemiBold
                }
            }
        }
        MouseArea {
            id: mouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: {
                btn.forceActiveFocus()
                btn.clicked()
            }
        }
        Keys.onReturnPressed: btn.clicked()
        Keys.onEnterPressed: btn.clicked()
        Keys.onSpacePressed: btn.clicked()
        Accessible.role: Accessible.Button
        Accessible.name: btn.label
        opacity: enabled ? 1 : 0.45
        Behavior on opacity { NumberAnimation { duration: 140 } }
    }

    component QuietLinkC: Rectangle {
        id: link
        property string label: ""
        property color fg: "#A2A7AF"
        property color hoverBg: "#1B1F25"
        property color ringColor: "#FFD7A3"
        signal clicked()
        activeFocusOnTab: true
        implicitWidth: linkText.implicitWidth + 16
        implicitHeight: 24
        radius: 6
        color: linkMouse.containsMouse ? hoverBg : "transparent"
        Behavior on color { ColorAnimation { duration: 120 } }

        Rectangle {
            visible: link.activeFocus
            anchors.fill: parent
            anchors.margins: -3
            radius: 8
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
