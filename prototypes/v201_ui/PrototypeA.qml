import QtQuick

// PROTOTYPE A — Ember Split (throwaway, not production code)
// Question: does a two-pane, Linear-inspired composition with persistent
// artwork and a calm single-column flow feel premium enough for AppInstall?
Item {
    id: root
    property bool dark: true
    property bool snapshotMode: false
    property string stage: "review"   // review | installing | success | failure
    property real progress: 0.0
    property bool techOpen: false
    property bool failTechOpen: false
    property bool launchFlash: false

    // Palette — graphite + warm ember accent, never purple.
    readonly property color bg: dark ? "#090A0C" : "#F4F3EF"
    readonly property color paneBg: dark ? "#0E1013" : "#ECEAE4"
    readonly property color bgTop: dark ? "#12151A" : "#F9F8F5"
    readonly property color text: dark ? "#F5F4F0" : "#16181B"
    readonly property color textSecondary: dark ? "#A0A5AD" : "#5E636A"
    readonly property color textTertiary: dark ? "#7B818A" : "#666B72"
    readonly property color hairline: dark ? "#23262B" : "#DAD7CF"
    readonly property color insetBg: dark ? "#14171B" : "#E8E5DD"
    readonly property color ghostHover: dark ? "#171A1E" : "#E2DFD7"
    readonly property color ghostBorder: dark ? "#2A2E34" : "#CFCCC4"
    readonly property color track: dark ? "#1E2228" : "#DDDAD2"
    readonly property color accent: dark ? "#E8A45C" : "#B9661F"
    readonly property color accentHover: dark ? "#F2B36D" : "#C87429"
    readonly property color accentPressed: dark ? "#D9944B" : "#A65A19"
    readonly property color accentInk: dark ? "#18130D" : "#FFF9F1"
    readonly property color glowColor: dark ? "#F3A756" : "#E79A4B"
    readonly property color warning: dark ? "#E8B16A" : "#9B5B16"
    readonly property color success: dark ? "#7BD8B0" : "#157A5B"
    readonly property color danger: dark ? "#F08A7A" : "#B33A2B"
    readonly property color focusRing: dark ? "#FFD7A3" : "#8A4A0E"
    readonly property color onPrimaryCheck: dark ? "#17130D" : "#FFFFFF"

    readonly property var steps: [
        { "label": "Verifying package", "detail": "Checking format and local file", "at": 0.12 },
        { "label": "Preparing application", "detail": "Allocating install location", "at": 0.28 },
        { "label": "Copying application files", "detail": "128.6 MB into your account", "at": 0.88 },
        { "label": "Registering launcher", "detail": "Adding Lumen to your applications", "at": 1.0 }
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
        interval: 80
        repeat: true
        onTriggered: {
            if (root.snapshotMode) return
            root.progress = Math.min(1, root.progress + 0.012 + 0.004 * Math.sin(root.progress * 21))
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

    // ── Shared root surface ──────────────────────────────────────────────
    Rectangle {
        anchors.fill: parent
        color: root.bg
        Behavior on color { ColorAnimation { duration: 220; easing.type: Easing.OutCubic } }
    }
    Rectangle {
        anchors.fill: parent
        opacity: root.dark ? 0.85 : 0.7
        gradient: Gradient {
            GradientStop { position: 0.0; color: root.bgTop }
            GradientStop { position: 0.42; color: "transparent" }
            GradientStop { position: 1.0; color: "transparent" }
        }
    }

    // ── Left artwork rail ────────────────────────────────────────────────
    Rectangle {
        id: leftPane
        anchors.left: parent.left
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        width: Math.max(300, Math.round(root.width * 0.35))
        color: root.paneBg
        Behavior on color { ColorAnimation { duration: 220; easing.type: Easing.OutCubic } }

        // one hairline; everything else relies on tone and space
        Rectangle {
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            width: 1
            color: root.hairline
            opacity: 0.7
        }

        Text {
            anchors.left: parent.left
            anchors.top: parent.top
            anchors.leftMargin: 32
            anchors.topMargin: 28
            text: "APPINSTALL"
            color: root.textTertiary
            font.family: "Adwaita Sans"
            font.pixelSize: 10
            font.weight: Font.DemiBold
            font.letterSpacing: 1.8
        }

        Glow {
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.top: parent.top
            anchors.topMargin: 42
            width: 430
            height: 430
            glowColor: root.glowColor
            intensity: root.stage === "success" ? 0.34 : (root.stage === "failure" ? 0.16 : 0.28)
            Behavior on intensity { NumberAnimation { duration: 420; easing.type: Easing.OutCubic } }
        }

        Image {
            id: artwork
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.top: parent.top
            anchors.topMargin: 142
            width: 178
            height: 178
            source: "assets/lumen.png"
            sourceSize: Qt.size(356, 356)
            smooth: true
            fillMode: Image.PreserveAspectFit
            scale: root.stage === "installing" ? 0.955 : 1.0
            opacity: root.stage === "failure" ? 0.72 : 1.0
            Behavior on scale { NumberAnimation { duration: 420; easing.type: Easing.OutCubic } }
            Behavior on opacity { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
        }

        Column {
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.top: artwork.bottom
            anchors.topMargin: 34
            width: parent.width - 48
            spacing: 7
            Text {
                width: parent.width
                text: "Lumen"
                color: root.text
                font.family: "Adwaita Sans"
                font.pixelSize: 34
                font.weight: Font.DemiBold
                font.letterSpacing: -0.7
                horizontalAlignment: Text.AlignHCenter
            }
            Text {
                width: parent.width
                text: root.stage === "success" ? "Installed and verified" : "Version 2.4.1"
                color: root.stage === "success" ? root.success : root.textSecondary
                font.family: "Adwaita Sans"
                font.pixelSize: 14
                font.weight: root.stage === "success" ? Font.DemiBold : Font.Normal
                horizontalAlignment: Text.AlignHCenter
                Behavior on color { ColorAnimation { duration: 240 } }
            }
        }

        Column {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.leftMargin: 32
            anchors.rightMargin: 32
            anchors.bottomMargin: 30
            spacing: 5
            Text {
                text: "SOURCE"
                color: root.textTertiary
                font.family: "Adwaita Sans"
                font.pixelSize: 10
                font.weight: Font.DemiBold
                font.letterSpacing: 1.5
            }
            Text {
                width: parent.width
                text: "~/Downloads/Lumen-2.4.1.AppImage"
                color: root.textSecondary
                elide: Text.ElideMiddle
                font.family: "Adwaita Mono"
                font.pixelSize: 12
            }
        }
    }

    // ── Right working surface ────────────────────────────────────────────
    Item {
        id: rightBody
        anchors.left: leftPane.right
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.leftMargin: 54
        anchors.rightMargin: 54
        anchors.topMargin: 44
        anchors.bottomMargin: 34

        // ── 1. Review ────────────────────────────────────────────────────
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
                id: reviewColumn
                width: parent.width
                anchors.top: parent.top
                spacing: 0

                Row {
                    spacing: 8
                    Rectangle {
                        width: 6; height: 6; radius: 3
                        color: root.accent
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Text {
                        text: "READY TO INSTALL"
                        color: root.textSecondary
                        font.family: "Adwaita Sans"
                        font.pixelSize: 10
                        font.weight: Font.DemiBold
                        font.letterSpacing: 1.6
                    }
                }
                Item { width: 1; height: 16 }
                Text {
                    width: parent.width
                    text: "Add Lumen to your applications."
                    color: root.text
                    wrapMode: Text.Wrap
                    font.family: "Adwaita Sans"
                    font.pixelSize: 26
                    font.weight: Font.DemiBold
                    font.letterSpacing: -0.5
                }
                Item { width: 1; height: 12 }
                Text {
                    width: Math.min(parent.width, 450)
                    text: "Precision photo editor for RAW workflows, layered compositing, and color-critical export."
                    color: root.textSecondary
                    wrapMode: Text.Wrap
                    lineHeight: 1.42
                    font.family: "Adwaita Sans"
                    font.pixelSize: 14
                }
                Item { width: 1; height: 26 }

                // Compact inline metadata: labels over values, separated by hairlines.
                Row {
                    spacing: 22
                    width: parent.width
                    Repeater {
                        model: [
                            { "k": "FORMAT", "v": "AppImage" },
                            { "k": "SIZE", "v": "128.6 MB" },
                            { "k": "DESTINATION", "v": "This account" }
                        ]
                        delegate: Row {
                            spacing: 22
                            Column {
                                spacing: 5
                                Text {
                                    text: modelData.k
                                    color: root.textTertiary
                                    font.family: "Adwaita Sans"
                                    font.pixelSize: 10
                                    font.weight: Font.DemiBold
                                    font.letterSpacing: 1.3
                                }
                                Text {
                                    text: modelData.v
                                    color: root.text
                                    font.family: "Adwaita Sans"
                                    font.pixelSize: 14
                                    font.weight: Font.Medium
                                }
                            }
                            Rectangle {
                                visible: index < 2
                                width: 1
                                height: 30
                                color: root.hairline
                                anchors.verticalCenter: parent.verticalCenter
                            }
                        }
                    }
                }
                Item { width: 1; height: 22 }

                // Visible security guidance, quiet but unmistakable.
                Row {
                    width: parent.width
                    spacing: 12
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
                        width: parent.width - 14
                        spacing: 3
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
                Item { width: 1; height: 22 }

                // Minimal disclosure control.
                Item {
                    id: disclosure
                    width: parent.width
                    height: 28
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
                    id: techClip
                    width: parent.width
                    clip: true
                    height: root.techOpen ? techText.implicitHeight + 24 : 0
                    opacity: root.techOpen ? 1 : 0
                    Behavior on height { NumberAnimation { duration: 230; easing.type: Easing.OutCubic } }
                    Behavior on opacity { NumberAnimation { duration: 170 } }
                    Rectangle {
                        anchors.fill: parent
                        radius: 10
                        color: root.insetBg
                    }
                    Text {
                        id: techText
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 12
                        text: "path      ~/Downloads/Lumen-2.4.1.AppImage\n"
                            + "format    AppImage · 128.6 MB\n"
                            + "target    ~/.local/bin/lumen\n"
                            + "strategy  Direct FUSE launch (detected)\n"
                            + "signature Not signed — publisher unverified"
                        color: root.textSecondary
                        wrapMode: Text.Wrap
                        lineHeight: 1.45
                        font.family: "Adwaita Mono"
                        font.pixelSize: 11
                    }
                }
            }

            // Footer
            Item {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                height: 42
                Text {
                    visible: root.launchFlash
                    anchors.left: parent.left
                    anchors.verticalCenter: parent.verticalCenter
                    text: "Launch requested — demo only"
                    color: root.success
                    font.family: "Adwaita Sans"
                    font.pixelSize: 12
                }
                LinkA {
                    visible: !root.launchFlash
                    anchors.left: parent.left
                    anchors.verticalCenter: parent.verticalCenter
                    label: "Application Diagnostics"
                    fg: root.textSecondary
                    hoverBg: root.ghostHover
                    ringColor: root.focusRing
                }
                Row {
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 10
                    ActionA {
                        label: "Cancel"
                        primary: false
                        fgColor: root.text
                        ghostHover: root.ghostHover
                        ghostBorder: root.ghostBorder
                        ringColor: root.focusRing
                        onClicked: { /* prototype window stays open on cancel */ }
                    }
                    ActionA {
                        label: "Install Lumen"
                        hint: "↵"
                        primary: true
                        accentColor: root.accent
                        accentHover: root.accentHover
                        accentPressed: root.accentPressed
                        accentInkColor: root.accentInk
                        ringColor: root.focusRing
                        initiallyFocused: !root.snapshotMode && root.stage === "review"
                        onClicked: { root.stage = "installing" }
                    }
                }
            }
        }

        // ── 2. Installing ────────────────────────────────────────────────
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

                Row {
                    spacing: 8
                    Rectangle {
                        width: 6; height: 6; radius: 3; color: root.accent
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Text {
                        text: "INSTALLING"
                        color: root.textSecondary
                        font.family: "Adwaita Sans"
                        font.pixelSize: 10
                        font.weight: Font.DemiBold
                        font.letterSpacing: 1.6
                    }
                }
                Item { width: 1; height: 16 }
                Item {
                    width: parent.width
                    height: 54
                    Text {
                        anchors.left: parent.left
                        anchors.bottom: parent.bottom
                        text: "Installing Lumen"
                        color: root.text
                        font.family: "Adwaita Sans"
                        font.pixelSize: 26
                        font.weight: Font.DemiBold
                        font.letterSpacing: -0.5
                    }
                    Text {
                        anchors.right: parent.right
                        anchors.bottom: parent.bottom
                        text: root.stepPercent() + "%"
                        color: root.text
                        font.family: "Adwaita Sans"
                        font.pixelSize: 42
                        font.weight: Font.DemiBold
                        font.letterSpacing: -1.4
                    }
                }
                Item { width: 1; height: 22 }

                // Thin determinate track with a soft leading edge.
                Item {
                    id: track
                    width: parent.width
                    height: 4
                    Rectangle {
                        anchors.fill: parent
                        radius: 2
                        color: root.track
                    }
                    Rectangle {
                        anchors.left: parent.left
                        anchors.top: parent.top
                        anchors.bottom: parent.bottom
                        width: Math.max(4, Math.min(parent.width, parent.width * root.progress))
                        radius: 2
                        color: root.accent
                        Behavior on width { NumberAnimation { duration: 170; easing.type: Easing.OutCubic } }
                    }
                    Glow {
                        anchors.centerIn: parent
                        anchors.horizontalCenterOffset: Math.max(4, Math.min(parent.width, parent.width * root.progress)) - parent.width / 2
                        width: 54; height: 54
                        glowColor: root.accent
                        intensity: 0.55
                        falloff: 0.56
                    }
                }
                Item { width: 1; height: 32 }

                Repeater {
                    model: root.steps
                    delegate: Item {
                        width: parent.width
                        height: 54
                        readonly property bool done: root.stepDone(index)
                        readonly property bool active: root.stepActive(index)

                        // Leading state glyph
                        Rectangle {
                            x: 0
                            y: 2
                            width: 18; height: 18; radius: 9
                            color: done ? Qt.rgba(root.success.r, root.success.g, root.success.b, 0.16)
                                  : (active ? Qt.rgba(root.accent.r, root.accent.g, root.accent.b, 0.18)
                                            : "transparent")
                            border.width: done || active ? 0 : 1
                            border.color: root.hairline
                            Behavior on color { ColorAnimation { duration: 180 } }
                            Text {
                                anchors.centerIn: parent
                                visible: done
                                text: "✓"
                                color: root.success
                                font.family: "Adwaita Sans"
                                font.pixelSize: 11
                                font.weight: Font.Bold
                            }
                            Rectangle {
                                anchors.centerIn: parent
                                visible: active
                                width: 6; height: 6; radius: 3
                                color: root.accent
                            }
                        }
                        Column {
                            anchors.left: parent.left
                            anchors.leftMargin: 34
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.topMargin: -1
                            spacing: 3
                            Item {
                                width: parent.width
                                height: stepLabel.implicitHeight
                                Text {
                                    id: stepLabel
                                    text: modelData.label
                                    color: done ? root.textSecondary
                                           : (active ? root.text : root.textTertiary)
                                    font.family: "Adwaita Sans"
                                    font.pixelSize: 14
                                    font.weight: active ? Font.DemiBold : Font.Normal
                                    Behavior on color { ColorAnimation { duration: 180 } }
                                }
                                Text {
                                    anchors.right: parent.right
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: done ? "Done" : (active ? "In progress" : "Waiting")
                                    color: done ? root.success
                                           : (active ? root.accent : root.textTertiary)
                                    font.family: "Adwaita Sans"
                                    font.pixelSize: 11
                                    font.weight: Font.Medium
                                    visible: done || active
                                }
                            }
                            Text {
                                text: modelData.detail
                                color: root.textTertiary
                                font.family: "Adwaita Sans"
                                font.pixelSize: 12
                                visible: active || done
                                opacity: active ? 1 : 0.55
                            }
                        }
                    }
                }
            }

            Item {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                height: 42
                Text {
                    anchors.left: parent.left
                    anchors.verticalCenter: parent.verticalCenter
                    text: "Safe to cancel — partial files are removed."
                    color: root.textTertiary
                    font.family: "Adwaita Sans"
                    font.pixelSize: 12
                }
                ActionA {
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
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

        // ── 3. Success ───────────────────────────────────────────────────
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
                Row {
                    spacing: 8
                    Rectangle {
                        width: 6; height: 6; radius: 3; color: root.success
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Text {
                        text: "INSTALLED & VERIFIED"
                        color: root.success
                        font.family: "Adwaita Sans"
                        font.pixelSize: 10
                        font.weight: Font.DemiBold
                        font.letterSpacing: 1.6
                    }
                }
                Item { width: 1; height: 22 }
                Rectangle {
                    width: 42; height: 42; radius: 21
                    color: Qt.rgba(root.success.r, root.success.g, root.success.b, 0.14)
                    Text {
                        anchors.centerIn: parent
                        text: "✓"
                        color: root.success
                        font.family: "Adwaita Sans"
                        font.pixelSize: 21
                        font.weight: Font.Bold
                    }
                }
                Item { width: 1; height: 20 }
                Text {
                    width: parent.width
                    text: "Lumen is ready."
                    color: root.text
                    font.family: "Adwaita Sans"
                    font.pixelSize: 30
                    font.weight: Font.DemiBold
                    font.letterSpacing: -0.7
                }
                Item { width: 1; height: 12 }
                Text {
                    width: Math.min(parent.width, 430)
                    text: "Installed and verified. Open it now, or find it anytime in your applications menu."
                    color: root.textSecondary
                    wrapMode: Text.Wrap
                    lineHeight: 1.42
                    font.family: "Adwaita Sans"
                    font.pixelSize: 14
                }
                Item { width: 1; height: 28 }
                Row {
                    spacing: 24
                    Repeater {
                        model: ["Application files", "Desktop launcher", "Version 2.4.1"]
                        delegate: Row {
                            spacing: 7
                            Text {
                                text: "✓"
                                color: root.success
                                font.family: "Adwaita Sans"
                                font.pixelSize: 12
                                font.weight: Font.Bold
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Text {
                                text: modelData
                                color: root.textSecondary
                                font.family: "Adwaita Sans"
                                font.pixelSize: 12
                            }
                        }
                    }
                }
            }

            Item {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                height: 42
                Text {
                    anchors.left: parent.left
                    anchors.verticalCenter: parent.verticalCenter
                    visible: root.launchFlash
                    text: "Launch requested — demo only"
                    color: root.success
                    font.family: "Adwaita Sans"
                    font.pixelSize: 12
                }
                LinkA {
                    visible: !root.launchFlash
                    anchors.left: parent.left
                    anchors.verticalCenter: parent.verticalCenter
                    label: "Application Diagnostics"
                    fg: root.textSecondary
                    hoverBg: root.ghostHover
                    ringColor: root.focusRing
                }
                Row {
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 10
                    ActionA {
                        label: "Done"
                        primary: false
                        fgColor: root.text
                        ghostHover: root.ghostHover
                        ghostBorder: root.ghostBorder
                        ringColor: root.focusRing
                        onClicked: root.stage = "review"
                    }
                    ActionA {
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
                }
            }
        }

        // ── 4. Failure ───────────────────────────────────────────────────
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
                Row {
                    spacing: 8
                    Rectangle {
                        width: 6; height: 6; radius: 3; color: root.danger
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Text {
                        text: "INSTALLATION STOPPED"
                        color: root.danger
                        font.family: "Adwaita Sans"
                        font.pixelSize: 10
                        font.weight: Font.DemiBold
                        font.letterSpacing: 1.6
                    }
                }
                Item { width: 1; height: 18 }
                Text {
                    width: parent.width
                    text: "Lumen wasn’t installed."
                    color: root.text
                    font.family: "Adwaita Sans"
                    font.pixelSize: 28
                    font.weight: Font.DemiBold
                    font.letterSpacing: -0.6
                }
                Item { width: 1; height: 12 }
                Text {
                    width: Math.min(parent.width, 450)
                    text: "AppInstall couldn’t finish copying application files. No partial installation was kept on your system."
                    color: root.textSecondary
                    wrapMode: Text.Wrap
                    lineHeight: 1.42
                    font.family: "Adwaita Sans"
                    font.pixelSize: 14
                }
                Item { width: 1; height: 24 }
                Rectangle {
                    width: parent.width
                    height: 1
                    color: root.hairline
                }
                Item { width: 1; height: 16 }
                Item {
                    width: parent.width
                    height: 28
                    activeFocusOnTab: true
                    Rectangle {
                        anchors.fill: parent
                        anchors.leftMargin: -8
                        anchors.rightMargin: -8
                        radius: 7
                        color: failMouse.containsMouse ? root.ghostHover : "transparent"
                    }
                    Rectangle {
                        visible: parent.activeFocus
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
                        }
                        Text {
                            text: "Technical details"
                            color: root.textSecondary
                            font.family: "Adwaita Sans"
                            font.pixelSize: 12
                            font.weight: Font.Medium
                        }
                    }
                    MouseArea {
                        id: failMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            parent.forceActiveFocus()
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
                    Behavior on height { NumberAnimation { duration: 230; easing.type: Easing.OutCubic } }
                    Behavior on opacity { NumberAnimation { duration: 170 } }
                    Rectangle {
                        anchors.fill: parent
                        radius: 10
                        color: root.insetBg
                    }
                    Text {
                        id: failText
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 12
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

            Item {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                height: 42
                LinkA {
                    anchors.left: parent.left
                    anchors.verticalCenter: parent.verticalCenter
                    label: "Application Diagnostics"
                    fg: root.textSecondary
                    hoverBg: root.ghostHover
                    ringColor: root.focusRing
                }
                Row {
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 10
                    ActionA {
                        label: "Done"
                        primary: false
                        fgColor: root.text
                        ghostHover: root.ghostHover
                        ghostBorder: root.ghostBorder
                        ringColor: root.focusRing
                        onClicked: root.stage = "review"
                    }
                    ActionA {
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
                }
            }
        }
    }

    // ── Custom controls (prototype-only, no default Qt Quick Controls) ───
    component ActionA: Rectangle {
        id: btn
        property string label: ""
        property string hint: ""
        property bool primary: true
        property bool initiallyFocused: false
        property color accentColor: "#E8A45C"
        property color accentHover: "#F2B36D"
        property color accentPressed: "#D9944B"
        property color accentInkColor: "#18130D"
        property color fgColor: "#F5F4F0"
        property color ghostHover: "#171A1E"
        property color ghostBorder: "#2A2E34"
        property color ringColor: "#FFD7A3"
        signal clicked()

        activeFocusOnTab: true
        focus: initiallyFocused
        implicitHeight: 42
        implicitWidth: contentRow.implicitWidth + 36
        radius: 10
        color: {
            if (!enabled) return Qt.rgba(fgColor.r, fgColor.g, fgColor.b, 0.15)
            if (primary) return mouse.pressed ? accentPressed : (mouse.containsMouse ? accentHover : accentColor)
            return mouse.pressed ? Qt.rgba(fgColor.r, fgColor.g, fgColor.b, 0.10)
                 : (mouse.containsMouse ? ghostHover : "transparent")
        }
        border.width: primary ? 0 : 1
        border.color: ghostBorder
        scale: mouse.pressed ? 0.975 : 1.0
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
            id: contentRow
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

    component LinkA: Rectangle {
        id: link
        property string label: ""
        property color fg: "#A0A5AD"
        property color hoverBg: "#171A1E"
        property color ringColor: "#FFD7A3"
        signal clicked()
        activeFocusOnTab: true
        implicitWidth: linkText.implicitWidth + 14
        implicitHeight: 28
        radius: 7
        color: linkMouse.containsMouse ? hoverBg : "transparent"
        Behavior on color { ColorAnimation { duration: 120 } }

        Rectangle {
            visible: link.activeFocus
            anchors.fill: parent
            anchors.margins: -3
            radius: 9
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
