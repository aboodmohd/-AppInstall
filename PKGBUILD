# Maintainer: Abood <abood@localhost>
pkgname=abood-appinstall
pkgver=1.10.4
pkgrel=1
pkgdesc="Double-click installer for AppImage, Flatpak, DEB, and RPM files on Linux desktops"
arch=('any')
install=appinstall.install
url="https://github.com/aboodmohd/-AppInstall"
license=('MIT')
depends=('bash' 'coreutils' 'xdg-utils' 'python' 'pyside6' 'curl'
         'qt6-declarative')
optdepends=('polkit: graphical update authentication' 'flatpak: Flatpak installation' 'kdialog: KDE dialogs' 'zenity: GNOME and Xfce dialogs' 'libnotify: notifications' 'fuse2: AppImage mounting' 'squashfs-tools: passive AppImage preview' 'podman: rootless DEB/RPM containers' 'distrobox: DEB/RPM integration' 'libarchive: package inspection' 'binutils: optional static ELF dependency checks')
backup=()

source=('install.sh'
        'appinstall'
        'io.github.aboodmohd.AppInstall.desktop'
        'io.github.aboodmohd.AppInstall.AppImageReview.desktop'
        'confirm.py'
        'manager.py'
        'manager_qml.py'
        # QML prototype files. Like the icon sources above, the repo keeps
        # them under manager_ui/ and exposes them through distinct root-level
        # symlinks, because makepkg resolves every local source by its
        # basename at $startdir/ and cannot read subdirectory sources.
        'manager-ui-qmldir'
        'manager-ui-Theme.qml'
        'manager-ui-main.qml'
        'manager-ui-AppCard.qml'
        'result_ui.py'
        'package_meta.py'
        'install_mode.py'
        'detach_native_launchers.sh'
        'appinstall.install'
        'qt_compat.py'
        'ui_style.py'
        'settings.py'
        'appimage_backend.py'
        'appimage_updates.py'
        'fuse_probe.py'
        'native_backend.py'
        'container_backend.py'
        'container_ui.py'
        'launch_monitor.py'
        'lazy_imports.py'
        'workers.py'
        'staging.py'
        'install_engine.py'
        'recovery.py'
        'doctor.py'
        'runtime_probe.py'
        'diagnostics_core.py'
        'diagnostics_ui.py'
        'url_install.py'
        'url_dialog.py'
        'flathub_catalog.py'
        'catalog_metadata.py'
        'catalog_artwork.py'
        'catalog_browse.py'
        'repository_catalog.py'
        'update_engine.py'
        'repository_upgrades.py'
        'portable_update.py'
        'release_manifest.py'
        'README.md'
        'LICENSE'
        'LAUNCH_DIAGNOSTICS.md'
        'INTEGRATION_TESTING.md'
        'CHANGELOG.md'
        'RELEASE_NOTES.md'
        'INSTALL.md'
        'UPGRADE.md'
        'TESTING.md'
        'KNOWN_LIMITATIONS.md'
        'SECURITY_REVIEW.md'
        'integration.py'
        'source_transaction.py'
        'STABLE_ACCEPTANCE.md'
        'STABLE_READINESS.md'
        'STABLE_RELEASE_AUDIT.md'
        'DEPENDENCY_LICENSE_AUDIT.md'
        # Application icon (official AppInstall logo: blue folder, white download
        # arrow, green checkmark). Distinct source basenames are required because
        # makepkg resolves local sources by basename at $startdir/; the exact
        # approved artwork is preserved at every size (16x16 and 24x24 are
        # downscaled from the smallest supplied 32px render; never upscaled from
        # the largest image). Installed destinations keep the hicolor names.
        'appinstall-16.png'
        'appinstall-24.png'
        'appinstall-32.png'
        'appinstall-48.png'
        'appinstall-64.png'
        'appinstall-128.png'
        'appinstall-256.png'
        'appinstall-512.png'
)
b2sums=(
        'f4fbee5d78cef429c1228c95ffc09fa6f6a64d606f8994583a106ac0de4880fb38e4eff79fcdce19fc43daa472f99846107f1e058faaa52689c4f1fe52448292'
        'bc548ac89779449e13142a2418be98e1f1cb4a220cbc0bbb4f283ef4a6c5655132a45ce07011018153a8f152798fbaea53a34bd4020a222311db9c821a2abb21'
        'e9c70963450a6d407b94498d3f13afe5bacd0e15631f43a4eb6131636b077cd90e3d9b1055817b24d5143a40864fde7a5d3d0f64e5203e8851a047854fda1d4c'
        'fc142c2b03f263a36ab1d024beaecebccf29af32e15f7ec78b27b21ccdc81675a812b54dba6015601c6b4d57fb4ba00a54f19f5bad4a97e864b4e450a06375a4'
        '204d25189357d03790ec0baccc02dbe648c39ca554ae3cfe408d35d78c2148dc3502e8e149c53d26e3e3982dae9eab5b89eade38889fdf0dcc747db1e59bb62c'
        '23f6424b52a5e3ac753579fd3f65e1c4ed2ba7500227f05222b00069eef0452aa8d068e11c282c959eef6dc1d27a0843e61433a7bfd0c0bd7714f925161aeaeb'
        'a76e5d32181ae0d8d33afcda58b8f51ae2af8ec8a531d56599a4982a670635126ceb7fa842044e3e749f95f04795a21d94e40d02269d7cc06984c9574b4938ba'
        '45989cba16c5c75e2350ec185e4a0e86ed4f7646e8a612f6e1d1ef15c9a46a7048e1f47508440f549a2c1f154cdee45d30664de5a92acadae724e58995f0fa32'
        'fc297826f880bcbf84243020009d5b8bdd224d1cd6a6cd4ad15c4124738211fe24a35020f366204b2575f7b758d6ca09e5a4dc99b0739432a94f397dc9c28fe7'
        'dba5fe29c09b25a6f96ba01f1f36f8a9a4345e6f9c6fc00a1c7a9dbf6f741874ab305dac9f01e4961c429c55e4bb19894d11af153951e31026957682382ca800'
        '1e64cd014a7212a9d5e8b9311852193789b20dbafb6cb7558a0e40149e048e202194e0c1bc359758efeb06a9f656fa0a5946743bd1fc6272effe961577eaea27'
        '4335b56f8ab40656a9eb98e55fc17d74b683dda0ceff0b815dc7e3c8b33cb2219b52ff60ac1a4350c2b7d2520a794815a4f7a1b6b17a3300a6b289e7da9383be'
        '8066a8845498a1c4079c60ccbab4ff7a6f6218dcecc7937a296719a26b119262e7d9fa28f6b3582476b7634387fccf6e10a178c2f0a28981841119e0f0e904de'
        'b057f8d4a7c4b2a1165777fbb6d1cbe09b9a957990962774f5ce3429154d36c9027cb8bd25ca0cdd3384cfcc8467c29a1a4989b4db943f4142504ca186219b42'
        'f599659aa13cdd1368e33b9365032bc227d48b86d943d45d249db4a4f7ea2009f71ce529b6638a6c5d92c64b96e12333fa1847348a5d69107ec5ab4321de30dc'
        '1a3f4adcc7e1f822f8b9686c6653fe7eb41029bebd79f662bc919323451194a64f009035fd265616de9b4a1ca4f01ed8b1cd837afcd4912732f01cb42600f16f'
        'ecb167e735b2eb0756fa05ff729caa8494ca1a1d886fe15402f0d2da31087a2e42ec54c1a6b18baca25c66322e5d9ee09fc65e662152604f857f3a0eea58bd83'
        '70860dff7f45ec53052553484d0ef0f1a9265fefb6a4fa925db78cec603a6b21ae45932302d59135b6c7d91a7c0cea282a607060aa286993d970a747bcc5863d'
        '95dee6e7a69029c69fbd7136f3f650141380b84c4b8dc18bde982e0804e467186af82ee2dc20057acbf55f7086745df3e1927e1b75a6a701c1e762be780237c2'
        '62a8933b0fca223ad76d22de626607c71e1bac6b2bdd6cea7dfca7a6993778059ab111fc4a9f79427fde23c3193259c2e73e4e35297b34efc97783053f2fae97'
        'f27f6f78f5e835752bfff1abdee59c2c731a6e20b9e592a43fa1d1d9130ee446658acbdb4dd65ca8d0214abc6affeaaa499ab134f9361d892ee723a13e690cb4'
        '75c2c40a7e83c05e100fc49f479f15eeeb19efb736fa6c3a4239060a1571a6b1188aeba95b5c1c1a587c753c0a006fcd9ba6213cb85e3f9c10070a05bc077ddd'
        '8e9b705959fc0b9d21b76a8d7b4aaf2294d13cf7bb84afbc8af114ef072ed4f1d592936d64afc824da3c9ff7786ef2601c8130d375ec342942adcde59e5fc85f'
        'f19e42659025ba1765719d72e1c6fd17321edd29955b78cd05ff9fd995738d5b40fb8f5b65c68e601e63a080f5c62b487bf1f6bb3b4b30e102bd510f18ad0003'
        '10156c06f1fc57d1cc019df26ddf756e6a99be8b575f08d7847b098da4a05df2ce59a9103ccf8019d5b34325f62109450bfb7662ef3d799f9704484f12be0c9a'
        'c4cf5d70e967a028bbaa24c3f1a8bac49b3b0d6a2f966b0a3bd82054eb6a6514768dd240f55c58893517c9eca63b477652df0b3b5a2edfc99666a1370febb5e2'
        '29d67c943730a12d002b3cd5e7694c9d83acd36dad78c87c234134e05d922bc91c5a5381eed0f95211d7c0c5a4910f8c224944665e94b6524abc69df0110a923'
        '562011a78fa039b64e60587f40f9ffa7c7ad956ff7eee7f2181d5551ae690b1433015ac181703004fdcc13ea58b6cfde7f587ee938f87ad54dba283aa83111f9'
        '9015b44c2ee462a65a4a0e7a2d6c0552ff5c4c7865a275b06b0158b13d47d80af0f1f1cb1fc9b624ae8f4e1a6443677a92e37a9c35325b39652e37429253304b'
        '842447134946c4c2e52f9ce9ad9b78b2fabf875c3cedb3dc9d22d155a36e99ae5df85da037a83548c0d46911a59b985367640e445886e933ce1aae1e99482a11'
        'b0eea13f1e7b6a89e3e29e3be9987c2beb5110be8733cd7bbbd316a9bb563142c8c2eee83904c4e93b03351eec72e6877ce471f4d32c7c6c29bda97154662099'
        '514cb6f916afb53289ee53a52875a4cc399ad2047376b21f87f35d000815146bd4b605e300e2f8f8c46a761958263267fe08143f8248c3d97d614a7d17b4a64b'
        '917e526225a8f4fae9eb5d9d88449280b071f99e6d76d198cb8e1540b6de6283cd1d1f92c63ada4d7313cf98eed4041b6f3a1dedff087a7fed8a0b3b5f53436f'
        'ebce41f829e271c43221688073c733c0396aeef3f4da3983e54f8bf3949bda2116e545a0a89fcbd1685f324668b5525db359871b7a877c436787a19775f57102'
        '0708542e3415b1c99f28538201aa0dc958602aa8d3811e28412e4c600e391545f20d2fb77f1cd51e3e9940f73168a90fe4e04815f40fda08944caac38de41543'
        '9ea85cb5fc48df56560227f8435535a5d43f11e87f798ebd859f7d0c036b3709a3e1ea0b94448d8e63b1ce4864a31df32ac4e6910b983cfcfb9782f6b21fdd72'
        '68abf6af5dd5f7d5633d2a255e07803344d390b04c4192137e2fa79640acb70a93d6004389b2a858c28d0bcb0d402adf5029e2676d67b78bb934871d83f29f1e'
        '2dc7bd3fadb20d198c508e62aa37788488c2e2691d419daf729a77078963fb337dfee91981401b136045428503670159a7601097ac2c8c3247d067149935b8e4'
        '7ff2586c88a8cf9c3819fce91e1068ef8c409108b9b3ae859d1518e720863a6090b7973cec2c1606dac288421e30375390034f490d66478ab669c2dafcf6a568'
        '1dda639082f3f11dfed1857be70fcf3d46b60a7a6435367bb1096e802f62d0aa34bcabd526da3ba4f9c1234b8913311f0c396400642f1ac91150b21018b77215'
        '35d905cfe9945674c4337808552eccdd9936d7ce56d90c41f5639dbc32856049e024e8aa3ecb31814c946d54f618a9bd35163e77803ca7fcf90aa448bd10102d'
        '3699889c9be8c363031962a3d6093053e05cf4099fe0a063794b17edf42d919079d87115ed40b5b50e317a375b16a267d2aa8dab190f2601a693ee242dc53c6b'
        '2f25cc87d03ca14c8c84cd235c25b67aea54a0c135ba3e75e9e0e2e28170610a0b387552a700e053563a28df5f187cd0996da16c964b4ee217eb874b13323e92'
        '636365e1f4cda3878c863cfc83ba84ddf7f531bd9306d616639e750fe6ab6c704817c580b48b2a528251a84fa5feca4a70d1710bb785dfac22e4cfd28dd4cac6'
        '1067eba8d05af741782fd280ee86ce5dd74a5a731b33c183fcffc17923f2d8c74ca61bb4ce2c1db6ece14d08ea68f642a172d4eee5861f47fcd3b4cbbe3f7212'
        'c8428be68742265c4e5fe78359fb1746fb68be592c7e18c054feba8b1891d087839c26382c19e75990968255b08a55b8a6e6c65a1631cce94a74afd924e3309a'
        '16accc43524e2f19ca24d31a8e3a8ddd1d21cbf2964cb6462a156949649bf8c94907df3dde01b5abecb88d44b6c67920385b28e71cc6e7508e77b748c4d39e94'
        'fb989f8ee11448944229f9268b47ac9c645191f1cf58943837b3215dd596decf989bd023d8bf7b1444f5d3be36aa58059e86e8693d192c606d6c3fe43ec47c77'
        'aa57bc6a30118876bba2d2360383e2bb13b43738dc8d87296f7cfa53df1c19c3b2348dd1a4ffb00199a8a06a0f0dbf285edd7e33edffad02e98a9f07c29fb72d'
        'eb7caf4bc1e66f0db898e56dd98926b96b7afbf5b1a561aff75f06e93bbe0ad45f169230f0938c76d9770ce82b4895295a7c47e94b1fbd1b7a70c455dbd0ad4a'
        'a1f5306617662ac22b31800071e80033ab96afbcff7605bca9db05d855e489f85d326f158f8af0a033c7755c7c8015aadc6bcc574f24437b4769da459f5bed99'
        '829a73acd2b4ab8b37631a59c98c88a77cf9e396ed40bae7511f2fd0e797d7dfe7ba1aef16f031d1a7c94f813df166ae2fc9abd3284e9765b131cd5172c85781'
        '2652fb3d309f54d98723e19ebd66d4ebb73e32f36d2fe7bf4fa137deac8ea72326aa90e4299c5d0383a96fd583e79463b83859cadf4e709da46f69a3fc58296f'
        '6be1092cf2b903eea9fca19751a0bf1caebb9be149b2375c5315ec776e2fbe0f8dfaf45106bb27f5f07a3d863baca29516bfa140552391d050444ea9fcd273d9'
        '67c9854c3ac526386d32a47382ea6092469c29ae56921fd939035e06bd3a2db4060ab6e0d7a0066b75211a97846b1e7f938031f1e17e2703b258d7f89346a24b'
        '0d31afab667717c0a490af8da91675455a5178c6607c5aa3953b9bec0c6a7adb915f028da0793a155f1f3443ad528a22c8558dd72c763c788764728e7131aab6'
        'c8e7bf349ffb0716c5e05b52f1c5b691b41fa2dced18655f181a08e40208fe556d722d2bf9dcfefcaf70bd5ae27bcfe738af6306d86db931e2ecc2658022d1d7'
        'd355008049e3d80256d5e49b960a112983af766b94a476786836c489b5d58b5bbc6319a8ea0a79fdbb67412732476e466a21866a6942631ae2fa5bf3a97d0599'
        'b6ce5b2017399ef07fa3819792861a6e0bbaba5b3484c186955db51d7de55039f62a42692a216954c21f45914022d3231ffa25f82ea00895cd6d0c6f9889f6b0'
        'ad9c11820ca12ef1062f4a995edc015ce8ab902fee1f0c04a3c8666caca8770f4d8bb7352df10c4768b958d0ccdf50d8167c08e0aa8a560857c09c9e8bca10e5'
        '2f17356411c62bfe54df87a45e3c98a54a29dc5707fb587876d7f3df241c6d601dd013e090fd9960db19d113ef7b433f95843592221bde58c9027afbd99ed07f'
        'b7fd9be519714fa463423e16a51059e1e40d3dda14fc0c6df3f7154b9864ab37f8981117f9af4ad5a82c37c92fef943c89641f11bef905ef6fc6f315d6cb287a'
        '1464312d4f2b59164b8a72a2fc606117558faf1a37b3006440ba2ff0da3e037082ed7e79746819b5847dc063b323f80e7106be9a268a2359fc8e57b7d2d371b7'
        '7eda9399d135de262eea9510dbb5ef1d8542745315ed2b3fbd2719e7f11589fedbd9467c565df7c54d2b5e1ef7c5a99e7def66c3768c912e4bde55970f02dfde'
        'b9f4fc6dfea1045401b6ce200708b3e601bcaad66bc04365104ff5c7219e142b6d613211fcf80cd905989a7706405826d68c37c26744ec48c6c4453b693c8800'
        'fd791c688383b4003c11bfe60149c2323d3b235f503efb41caca1ff8726872b1a4ba1e020e7f8f89550c6dc24452ecd0068941601505d6aeb6084d523f4f4291'
        '3ddf57baed22ab1a10dc3508dbd5ddb7ee676ccb97b93f1a584cc62dd5966195b2db4cdddedc0664ff4344640841e47eb5f058ba62282daa2844e2e9271a0af9'
        'f59647eb4fab4e470f4ea315f671621f7e4275596c3166a469070ab1c7bec638a38ac60823d225bd4290ba62ef92a3bdc53e8b6e3cbda830bf1ed0574a555f09'
        '48f56d95504710dc4ee0dc790aa11323ff82eb90ede2dee7da1d398f00714648333e098bebe4722645404081f016bfea5fe55fe79dff96d9839d9a60622ed47d'
        '93eee495efa0b17d12c4ccb9f5a3c9e5e0943c8f970380a2f02ed6cb9234feb81e97cfbcb30ce05df90726b897d6364e16cacba4ee2db5aef619bb0b78fc168a'
        '52d35713d301522f310302200c6dc53d2b79f683002814cc39fcc0667bb1957b27f28d50d0311c07e8a558a02f617a20858d49d7cd4275d7943a69f60bb9601a'
)
package() {
    install -Dm0644 "$srcdir/RELEASE_NOTES.md" "$pkgdir/usr/share/abood-appinstall/RELEASE_NOTES.md"
    install -Dm0755 "$srcdir/install.sh" "$pkgdir/usr/lib/$pkgname/appinstall-installer"
    for helper in container_backend.py container_ui.py launch_monitor.py lazy_imports.py workers.py manager.py manager_qml.py result_ui.py runtime_probe.py diagnostics_core.py diagnostics_ui.py url_install.py url_dialog.py flathub_catalog.py catalog_metadata.py catalog_artwork.py catalog_browse.py repository_catalog.py update_engine.py repository_upgrades.py portable_update.py staging.py install_engine.py recovery.py doctor.py; do
        install -Dm0644 "$srcdir/$helper" "$pkgdir/usr/lib/$pkgname/$helper"
    done
    # QML prototype of the My Applications screen (manager_qml.py loads it
    # from the directory next to the other helpers).
    install -Dm0644 "$srcdir/manager-ui-qmldir" "$pkgdir/usr/lib/$pkgname/manager_ui/qmldir"
    install -Dm0644 "$srcdir/manager-ui-Theme.qml" "$pkgdir/usr/lib/$pkgname/manager_ui/Theme.qml"
    install -Dm0644 "$srcdir/manager-ui-main.qml" "$pkgdir/usr/lib/$pkgname/manager_ui/main.qml"
    install -Dm0644 "$srcdir/manager-ui-AppCard.qml" "$pkgdir/usr/lib/$pkgname/manager_ui/AppCard.qml"
    install -Dm0644 "$srcdir/native_backend.py" "$pkgdir/usr/lib/$pkgname/native_backend.py"
    install -Dm0644 "$srcdir/appimage_backend.py" "$pkgdir/usr/lib/$pkgname/appimage_backend.py"
    install -Dm0644 "$srcdir/appimage_updates.py" "$pkgdir/usr/lib/$pkgname/appimage_updates.py"
    install -Dm0644 "$srcdir/fuse_probe.py" "$pkgdir/usr/lib/$pkgname/fuse_probe.py"
    install -Dm0644 "$srcdir/confirm.py" "$pkgdir/usr/lib/$pkgname/confirm.py"
    install -Dm0644 "$srcdir/package_meta.py" "$pkgdir/usr/lib/$pkgname/package_meta.py"
    install -Dm0644 "$srcdir/install_mode.py" "$pkgdir/usr/lib/$pkgname/install_mode.py"
    install -Dm0755 "$srcdir/detach_native_launchers.sh" "$pkgdir/usr/lib/$pkgname/detach-native-launchers.sh"
    install -Dm0644 "$srcdir/qt_compat.py" "$pkgdir/usr/lib/$pkgname/qt_compat.py"
    install -Dm0644 "$srcdir/ui_style.py" "$pkgdir/usr/lib/$pkgname/ui_style.py"
    install -Dm0644 "$srcdir/settings.py" "$pkgdir/usr/lib/$pkgname/settings.py"
    install -Dm0755 "$srcdir/appinstall" \
        "$pkgdir/usr/lib/$pkgname/appinstall"
    install -d "$pkgdir/usr/bin"
    ln -s "../lib/$pkgname/appinstall" "$pkgdir/usr/bin/$pkgname"
    install -Dm0644 "$srcdir/io.github.aboodmohd.AppInstall.desktop" \
        "$pkgdir/usr/share/applications/io.github.aboodmohd.AppInstall.desktop"
    # Pin the system launcher to the pacman-owned executable. A separate
    # source/user install may place an older appinstall first in PATH.
    # integration.py still rewrites its user-level launcher independently.
    sed -i 's|^Exec=appinstall %F$|Exec=/usr/bin/abood-appinstall %F|' \
        "$pkgdir/usr/share/applications/io.github.aboodmohd.AppInstall.desktop"
    install -Dm0755 "$srcdir/io.github.aboodmohd.AppInstall.AppImageReview.desktop" \
        "$pkgdir/usr/share/kio/servicemenus/io.github.aboodmohd.AppInstall.AppImageReview.desktop"
    # Use the pacman-owned executable even when ~/.local/bin/abood-appinstall
    # from a source/beta installation appears first in PATH.
    # The source installer rewrites its own menu to the user-local path.
    sed -i 's|^Exec=appinstall %f$|Exec=/usr/bin/abood-appinstall %f|' \
        "$pkgdir/usr/share/kio/servicemenus/io.github.aboodmohd.AppInstall.AppImageReview.desktop"
    # Application icon: install the official AppInstall logo to the freedesktop
    # hicolor theme at every supported size, keeping the installed name
    # io.github.aboodmohd.AppInstall.png in each size directory.
    for size in 16 24 32 48 64 128 256 512; do
        install -Dm0644 "$srcdir/appinstall-${size}.png" \
            "$pkgdir/usr/share/icons/hicolor/${size}x${size}/apps/io.github.aboodmohd.AppInstall.png"
    done
    install -Dm0644 "$srcdir/README.md" \
        "$pkgdir/usr/share/doc/$pkgname/README.md"
    install -Dm0644 "$srcdir/LICENSE" \
        "$pkgdir/usr/share/doc/$pkgname/LICENSE"
    # MIT is a license family, so ship this project's exact notice under
    # /usr/share/licenses as required by Arch packaging guidance.
    install -Dm0644 "$srcdir/LICENSE" \
        "$pkgdir/usr/share/licenses/$pkgname/LICENSE"
    install -Dm0644 "$srcdir/LAUNCH_DIAGNOSTICS.md" \
        "$pkgdir/usr/share/doc/$pkgname/LAUNCH_DIAGNOSTICS.md"
    install -Dm0644 "$srcdir/INTEGRATION_TESTING.md" \
        "$pkgdir/usr/share/doc/$pkgname/INTEGRATION_TESTING.md"
    install -Dm0644 "$srcdir/CHANGELOG.md" \
        "$pkgdir/usr/share/doc/$pkgname/CHANGELOG.md"
    install -Dm0644 "$srcdir/RELEASE_NOTES.md" \
        "$pkgdir/usr/share/doc/$pkgname/RELEASE_NOTES.md"
    install -Dm0644 "$srcdir/INSTALL.md" \
        "$pkgdir/usr/share/doc/$pkgname/INSTALL.md"
    install -Dm0644 "$srcdir/UPGRADE.md" \
        "$pkgdir/usr/share/doc/$pkgname/UPGRADE.md"
    install -Dm0644 "$srcdir/TESTING.md" \
        "$pkgdir/usr/share/doc/$pkgname/TESTING.md"
    install -Dm0644 "$srcdir/KNOWN_LIMITATIONS.md" \
        "$pkgdir/usr/share/doc/$pkgname/KNOWN_LIMITATIONS.md"
    install -Dm0644 "$srcdir/SECURITY_REVIEW.md" \
        "$pkgdir/usr/share/doc/$pkgname/SECURITY_REVIEW.md"
    for guide in STABLE_ACCEPTANCE.md STABLE_READINESS.md STABLE_RELEASE_AUDIT.md DEPENDENCY_LICENSE_AUDIT.md; do
        install -Dm0644 "$srcdir/$guide" "$pkgdir/usr/share/doc/$pkgname/$guide"
    done
}
