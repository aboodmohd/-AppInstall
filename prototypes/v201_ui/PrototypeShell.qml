import QtQuick

// Throwaway review shell. The floating switcher is deliberately outside the
// visual language being evaluated and is hidden in screenshots.
Item {
    id: shell
    width: 940
    height: 620
    property string variant: "A"
    property bool dark: true
    property string stage: "review"
    property bool snapshotMode: false
    property bool detailsOpen: false
    property bool showSwitcher: true
    property var variants: ({
        "A": { "file": "PrototypeA.qml", "name": "Ember Split", "w": 940, "h": 620, "minW": 820, "minH": 560 },
        "B": { "file": "PrototypeB.qml", "name": "Halo Focus", "w": 760, "h": 760, "minW": 640, "minH": 700 },
        "C": { "file": "PrototypeC.qml", "name": "Studio Canvas", "w": 1000, "h": 660, "minW": 860, "minH": 590 }
    })
    readonly property var spec: variants[variant]
    readonly property string activeStage: variantLoader.item ? variantLoader.item.stage : ""
    readonly property int orderIndex: variant === "A" ? 0 : (variant === "B" ? 1 : 2)
    signal variantStep(int delta)

    onVariantChanged: {
        // Interactive previews start at the review stage after switching.
        if (!snapshotMode) stage = "review"
    }

    function nextVariant(delta) {
        var keys = ["A", "B", "C"]
        var i = (orderIndex + delta + keys.length) % keys.length
        shell.variant = keys[i]
    }

    Rectangle {
        anchors.fill: parent
        color: shell.dark ? "#090A0C" : "#F2F1ED"
    }

    Loader {
        id: variantLoader
        anchors.fill: parent
        source: shell.spec.file
        onLoaded: {
            item.dark = Qt.binding(function() { return shell.dark })
            item.snapshotMode = Qt.binding(function() { return shell.snapshotMode })
            item.stage = Qt.binding(function() { return shell.stage })
            item.techOpen = Qt.binding(function() { return shell.detailsOpen })
            item.failTechOpen = Qt.binding(function() { return shell.detailsOpen })
        }
    }

    // ── Prototype-only switcher bar ──────────────────────────────────────
    Rectangle {
        id: switcher
        visible: shell.showSwitcher
        z: 1000
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 18
        width: barRow.implicitWidth + 22
        height: 44
        radius: 22
        color: "#16181D"
        border.color: "#3A3F48"
        border.width: 1
        opacity: 0.97

        Rectangle {
            anchors.fill: parent
            anchors.margins: 1
            radius: 21
            color: "transparent"
            border.color: "#FFFFFF"
            border.width: 1
            opacity: 0.07
        }

        Row {
            id: barRow
            anchors.centerIn: parent
            spacing: 4

            Rectangle {
                width: 32; height: 32; radius: 16
                color: prevArea.containsMouse ? "#2A2E36" : "transparent"
                Text { anchors.centerIn: parent; text: "‹"; color: "#F5F6F8"; font.pixelSize: 23; font.family: "Adwaita Sans"; y: -1 }
                MouseArea { id: prevArea; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: shell.nextVariant(-1) }
            }
            Rectangle {
                width: labelRow.implicitWidth + 20; height: 28; radius: 14
                color: "#23262D"
                Row {
                    id: labelRow
                    anchors.centerIn: parent
                    spacing: 8
                    Text {
                        text: "PROTOTYPE " + shell.variant
                        color: "#8D96A6"
                        font.family: "Adwaita Mono"
                        font.pixelSize: 10
                        font.letterSpacing: 0.8
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Text {
                        text: shell.spec.name
                        color: "#F7F8FA"
                        font.family: "Adwaita Sans"
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }
            }
            Rectangle {
                width: 32; height: 32; radius: 16
                color: nextArea.containsMouse ? "#2A2E36" : "transparent"
                Text { anchors.centerIn: parent; text: "›"; color: "#F5F6F8"; font.pixelSize: 23; font.family: "Adwaita Sans"; y: -1 }
                MouseArea { id: nextArea; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: shell.nextVariant(1) }
            }
            Rectangle { width: 1; height: 22; color: "#32363F"; anchors.verticalCenter: parent.verticalCenter }

            Rectangle {
                width: 32; height: 32; radius: 16
                color: themeArea.containsMouse ? "#2A2E36" : "transparent"
                Text {
                    anchors.centerIn: parent
                    text: shell.dark ? "☀" : "☾"
                    color: "#F5F6F8"
                    font.pixelSize: 16
                    font.family: "Adwaita Sans"
                }
                MouseArea { id: themeArea; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: shell.dark = !shell.dark }
            }
            Rectangle {
                width: 50; height: 32; radius: 16
                color: failArea.containsMouse ? "#3A2527" : "transparent"
                Text {
                    anchors.centerIn: parent
                    text: "Fail"
                    color: failArea.containsMouse ? "#FFB3A8" : "#A8AFBC"
                    font.family: "Adwaita Sans"
                    font.pixelSize: 12
                    font.weight: Font.DemiBold
                }
                MouseArea {
                    id: failArea
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: {
                        if (variantLoader.item) {
                            variantLoader.item.stage = "failure"
                        }
                    }
                }
            }
        }
    }

    Keys.onLeftPressed: nextVariant(-1)
    Keys.onRightPressed: nextVariant(1)
    Keys.onPressed: function(event) {
        if (event.key === Qt.Key_T) {
            shell.dark = !shell.dark
            event.accepted = true
        } else if (event.key === Qt.Key_F) {
            if (variantLoader.item) variantLoader.item.stage = "failure"
            event.accepted = true
        } else if (event.key === Qt.Key_1) {
            shell.variant = "A"; event.accepted = true
        } else if (event.key === Qt.Key_2) {
            shell.variant = "B"; event.accepted = true
        } else if (event.key === Qt.Key_3) {
            shell.variant = "C"; event.accepted = true
        }
    }

    focus: true
    Component.onCompleted: forceActiveFocus()
}
