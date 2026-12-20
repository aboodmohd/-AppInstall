import QtQuick

Item {
    id: root
    property bool dark: true
    property bool active: false
    property bool reduceMotion: false
    readonly property bool motion: active && !reduceMotion
    property string stage: "review"
    property var modelData: ({})
    readonly property var m: modelData
    readonly property bool indeterminate: m.fraction == null
    readonly property bool compact: width < 780
    readonly property color ink: dark ? "#f5f4f0" : "#16181b"
    readonly property color muted: dark ? "#a0a5ad" : "#53585e"
    readonly property color amber: "#e8a359"
    readonly property color line: dark ? "#30353c" : "#c8c6c0"
    readonly property color hover: dark ? "#202329" : "#e6e4df"
    readonly property color status: stage === "failure" ? "#ed795d" : stage === "success" ? "#53bc8b" : amber
    property bool expanded: false
    signal requested(string action)
    function has(action) { return (m.actions || []).indexOf(action) >= 0 }
    onStageChanged: {
        expanded = false
        body.contentY = 0
        if (motion) enter.restart()
    }
    onMotionChanged: if (!motion) { enter.stop(); pane.opacity = 1 }
    NumberAnimation { id: enter; target: pane; property: "opacity"; from: 0.65; to: 1; duration: 220; easing.type: Easing.OutCubic }
    component Label: Text {
        textFormat: Text.PlainText
        font.family: "Adwaita Sans"
        font.pixelSize: 15
        color: root.ink
        wrapMode: Text.Wrap
        width: parent.width
    }
    component Tag: Label {
        color: root.muted
        font.pixelSize: 11
        font.letterSpacing: 1.35
        font.weight: Font.DemiBold
    }
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0; color: dark ? "#12151a" : "#f9f8f5" }
            GradientStop { position: 0.42; color: dark ? "#090a0c" : "#f4f3ef" }
        }
    }
    Rectangle {
        id: rail
        width: root.compact ? 136 : Math.round(root.width * 0.35)
        height: root.height
        color: dark ? "#0e1013" : "#eceae4"
        clip: true
        Rectangle { anchors.right: parent.right; width: 1; height: parent.height; color: root.line; opacity: 0.6 }
        Tag { x: compact ? 16 : 32; y: 28; text: "APPINSTALL" }
        Glow { anchors.centerIn: art; width: rail.width * 1.5; height: width; glowColor: root.status; intensity: dark ? 0.24 : 0.34 }
        Image {
            id: art
            objectName: "appIcon"
            anchors.horizontalCenter: parent.horizontalCenter
            y: parent.height * 0.23
            width: Math.min(172, rail.width * 0.68, root.height * 0.28)
            height: width
            fillMode: Image.PreserveAspectFit
            source: m.iconSource || ""
            Accessible.name: "Application icon"
            Accessible.role: Accessible.Graphic
        }
        Label {
            id: name
            objectName: "appName"
            y: art.y + art.height + (compact ? 18 : 36)
            width: parent.width - 24
            anchors.horizontalCenter: parent.horizontalCenter
            horizontalAlignment: Text.AlignHCenter
            font.pixelSize: compact ? 18 : 34
            font.weight: Font.DemiBold
            maximumLineCount: 2
            elide: Text.ElideRight
            text: m.name || ""
        }
        Label { y: name.y + name.height + 8; horizontalAlignment: Text.AlignHCenter; color: muted; text: m.version || ""; maximumLineCount: 1; elide: Text.ElideRight }
        Column {
            visible: !!m.source && !compact && root.height > 510
            x: 32; y: parent.height - 66; width: parent.width - 64; spacing: 6
            Tag { text: "SOURCE" }
            Label { objectName: "packageSource"; text: m.source || ""; font.family: "monospace"; font.pixelSize: 12; color: muted; wrapMode: Text.NoWrap; elide: Text.ElideMiddle }
        }
    }
    Item {
        id: pane
        anchors { left: rail.right; right: parent.right; top: parent.top; bottom: parent.bottom
            leftMargin: compact ? 18 : 54; rightMargin: compact ? 18 : 54
            topMargin: height < 440 ? 20 : 42; bottomMargin: 28 }
        Flickable {
            id: body
            anchors { top: parent.top; left: parent.left; right: parent.right; bottom: footer.top; bottomMargin: 14 }
            clip: true
            contentWidth: width
            contentHeight: content.height
            boundsBehavior: Flickable.StopAtBounds
            activeFocusOnTab: contentHeight > height
            // Owner physical-test finding (v2.0.1): once the content stops
            // overflowing this scroll body leaves the tab chain, so it must
            // release the active focus first. Otherwise Qt warns that
            // activeFocusOnTab cannot drop to false while the Flickable is the
            // active focus item. Arrow-key scrolling still works while the
            // content overflows.
            onContentHeightChanged: if (contentHeight <= height && activeFocus) focus = false
            onHeightChanged: if (contentHeight <= height && activeFocus) focus = false
            Keys.onDownPressed: contentY = Math.min(Math.max(0,contentHeight-height),contentY+40)
            Keys.onUpPressed: contentY = Math.max(0,contentY-40)
            Column {
                id: content
                width: body.width
                spacing: 15
                Row {
                    spacing: 8
                    Rectangle { y: 5; width: 6; height: 6; radius: 3; color: root.status }
                    Tag { width: body.width - 16; text: m.eyebrow || ({review:"READY TO INSTALL", installing:"IN PROGRESS", success:"COMPLETE", failure:"NEEDS ATTENTION"})[stage] }
                }
                Label { objectName: "headline"; text: m.headline || m.name || ""; font.pixelSize: compact ? 22 : 27; font.weight: Font.DemiBold; maximumLineCount: 2; elide: Text.ElideRight }
                Label { visible: !!m.category; text: m.category ? "Problem type: " + m.category : ""; font.weight: Font.DemiBold }
                Label { visible: !!m.description; text: m.description || ""; color: muted; lineHeight: 1.3; maximumLineCount: 3; elide: Text.ElideRight }
                Grid {
                    width: parent.width
                    columns: 3
                    rowSpacing: 12
                    Repeater {
                        model: m.facts || []
                        delegate: Column {
                            required property var modelData
                            width: body.width / 3
                            spacing: 5
                            Tag { text: modelData.label.toUpperCase() }
                            Label { text: modelData.value; font.pixelSize: 14 }
                        }
                    }
                }
                Rectangle {
                    visible: !!m.warning
                    width: parent.width; height: notice.height
                    color: "transparent"
                    Rectangle { width: 2; height: parent.height; color: amber }
                    Label { id: notice; objectName: "securityNotice"; x: 14; width: parent.width-14; text: m.warning || ""; font.pixelSize: 14; lineHeight: 1.2; Accessible.name: text }
                }
                Column {
                    width: parent.width; spacing: 12; visible: stage === "installing"
                    Label { text: (m.stageText || "") + (indeterminate ? "" : "   " + Math.round(m.fraction*100) + "%") }
                    Rectangle {
                        width: parent.width; height: 5; radius: 3; color: root.line; clip: true
                        Rectangle {
                            height: parent.height; radius: 3; color: amber
                            width: parent.width * (indeterminate ? 0.27 : Math.min(1,Math.max(0,m.fraction)))
                            SequentialAnimation on x {
                                running: root.motion && stage === "installing" && indeterminate
                                loops: Animation.Infinite
                                NumberAnimation { to: body.width*0.73; duration: 1150; easing.type: Easing.InOutSine }
                                NumberAnimation { to: 0; duration: 1150; easing.type: Easing.InOutSine }
                            }
                            onWidthChanged: if (!indeterminate) x = 0
                        }
                    }
                }
                Action {
                    objectName: "detailToggle"
                    visible: !!m.technical && !m.transaction
                    surface: root; link: true
                    label: (expanded ? "▾  " : "▸  ") + (stage === "review" ? "Advanced details" : "Technical details")
                    onClicked: expanded = !expanded
                }
                Label { visible: expanded || !!m.transaction; text: m.technical || ""; font.family: "monospace"; font.pixelSize: 13; color: muted }
            }
        }
        Flow {
            id: footer
            anchors { bottom: parent.bottom; left: parent.left; right: parent.right }
            spacing: 8
            Action { id: diagnostics; objectName: "diagnostics"; surface: root; link: true; visible: has("diagnostics"); label: "Application Diagnostics"; onClicked: root.requested("diagnostics") }
            Action { id: logs; surface: root; link: true; visible: has("logs"); label: "View Logs"; onClicked: root.requested("logs") }
            Action { id: copy; surface: root; link: true; visible: has("copy"); label: "Copy Details"; onClicked: root.requested("copy") }
            Item {
                width: Math.max(0, footer.width - 2 - [diagnostics, logs, copy, primary, secondary].reduce((sum, item) => sum + (item.visible ? item.width + 8 : 0), 0))
                height: 1
            }
            Action {
                id: secondary
                objectName: "secondary"
                surface: root
                property string actionId: has("cancel") ? "cancel" : has("close") ? "close" : has("done") ? "done" : ""
                visible: !!actionId
                label: ({cancel:"Cancel",close:"Close",done:"Done"})[actionId] || ""
                onClicked: root.requested(actionId)
            }
            Action {
                id: primary
                objectName: "primary"
                surface: root; primary: true
                visible: !!m.primaryLabel
                label: m.primaryLabel || ""
                onVisibleChanged: if (visible) forceActiveFocus()
                onClicked: root.requested(m.primaryAction || "install")
            }
        }
    }
}
