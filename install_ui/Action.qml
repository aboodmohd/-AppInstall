import QtQuick

Rectangle {
    id: control
    required property string label
    required property Item surface
    property bool primary: false
    property bool link: false
    signal clicked()
    width: Math.min(implicitWidth, parent.width)
    implicitWidth: caption.implicitWidth + (link ? 10 : 36)
    height: link ? 32 : 42
    radius: 11
    activeFocusOnTab: visible && enabled
    // Owner physical-test finding (v2.0.1): a control that leaves the tab
    // chain (hidden by a stage transition, or disabled) must give up the
    // active focus first. Qt does not drop focus on hide, so otherwise the
    // binding above drops activeFocusOnTab to false while the control is
    // still the active focus item and Qt warns. Releasing focus here is the
    // focus lifecycle fix; it keeps Tab navigation, the focus ring and the
    // re-show forceActiveFocus intact.
    onVisibleChanged: if (!visible && activeFocus) control.focus = false
    onEnabledChanged: if (!enabled && activeFocus) control.focus = false
    Accessible.role: Accessible.Button
    Accessible.name: label
    Accessible.onPressAction: clicked()
    Keys.onPressed: event => {
        if ([Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space].indexOf(event.key) >= 0) {
            event.accepted = true
            if (!event.isAutoRepeat) clicked()
        }
    }
    color: primary ? (pointer.containsMouse ? "#ffbc72" : surface.amber)
                   : pointer.containsMouse ? surface.hover : "transparent"
    border.color: activeFocus ? surface.ink : link || primary ? "transparent" : surface.line
    border.width: activeFocus ? 2 : 1
    scale: pointer.pressed ? 0.975 : 1
    Behavior on scale { enabled: control.surface.motion; NumberAnimation { duration: 90 } }
    Behavior on color { enabled: control.surface.motion; ColorAnimation { duration: 130 } }
    Text {
        id: caption
        anchors.centerIn: parent
        text: control.label
        textFormat: Text.PlainText
        font.family: "Adwaita Sans"
        font.pixelSize: control.link ? 13 : 14
        font.weight: control.link ? Font.Normal : Font.DemiBold
        color: control.primary ? "#1c1005" : control.link ? control.surface.muted : control.surface.ink
    }
    MouseArea {
        id: pointer
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: control.clicked()
    }
}
