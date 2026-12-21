# Maintainer: Abood <abood@localhost>
pkgname=abood-appinstall
pkgver=2.0.1
pkgrel=1
pkgdesc="Double-click installer for AppImage, Flatpak, DEB, and RPM files on Linux desktops"
arch=('any')
install=appinstall.install
url="https://github.com/aboodmohd/-AppInstall"
license=('MIT')
depends=('bash' 'coreutils' 'xdg-utils' 'python' 'pyside6' 'curl'
         'qt6-declarative')
optdepends=('polkit: graphical update authentication' 'flatpak: Flatpak installation' 'kdialog: KDE dialogs' 'zenity: GNOME and Xfce dialogs' 'libnotify: notifications' 'fuse2: AppImage mounting' 'squashfs-tools: passive AppImage preview' 'podman: rootless DEB/RPM containers' 'distrobox: DEB/RPM integration' 'libarchive: package inspection' 'binutils: optional static ELF dependency checks')
optdepends+=('python-gobject: Flatpak bundle identity verification')
backup=()

source=('install.sh'
        'appinstall'
        'io.github.aboodmohd.AppInstall.desktop'
        'io.github.aboodmohd.AppInstall.AppImageReview.desktop'
        'confirm.py'
        'ember_ui.py'
        'install_ui_flow.py'
        'install-ui-EmberSplit.qml'
        'install-ui-Glow.qml'
        'install-ui-Action.qml'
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
        'installation_audit.py'
        'desktop_shortcuts.py'
        'icon_resolver.py'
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
        '2f26d1c105e6e4f692917dc94d078ca517f5b86b0168a4093023dfff1795b409bacb46ad3d21c5d2af956b0497b8acc486721169a07bfe893717448a5a54de2c'
        '14e76eb9f63a869bf9d9cd2eb931f09a86d0823863c4ad4bc672bf931c9553b42553ec57104e7cba2ba3497c9dd81b7d678d34d75484f6e1b2c9da4c1fc9ea8c'
        '2563286866698f11d011ead2d590ddfcb124fc4c22eb401a77f23b5b95ca134470023c2d6584092e7cd9524ef3d939044a7b437918c98beb3fcc5bf92e0a3caf'
        'fc142c2b03f263a36ab1d024beaecebccf29af32e15f7ec78b27b21ccdc81675a812b54dba6015601c6b4d57fb4ba00a54f19f5bad4a97e864b4e450a06375a4'
        '696c639403cba00a1c73f02c5d5f86bdb8152a1e6c079f0191eaaa42a559e47a72e67ebc2c173c045e8e857622ae0c95986c45dbf3380fee24912c20d6f919fb'
        '7f5f77331b443bced6190db433ddf48933b4ed51ad4ff196357a659db13c8ded129daf3e6f8775c409e0a58a89c0cab68f3ff1ea09f6c357880c8d67b6ecfed7'
        '1254f718a51e96de9a235e47e87e2f33c7da70a42272b6586dc52fff40dce5de7a0c1dee09af8986d806ed5b5ad2893775ddef4dab9e5775c3c3ba4d8216b8e1'
        '203dd0e35bbceee9309bd5d1f2d0a4ca010d5827360ba29d9f497c7fecbefd543f9fd4de89fd38b27469b72af36ef3013b84eaf72b388224ed01198c4c3e13e5'
        '7012b4b17ccf6d14c0fac8ca7f2a61824e094120dd05f8ab8e8415cd29c037709d17bdc8aa5a67fae58bd557992fa1a6eb7b9d233c3e4fa868b2e5f65b9f014b'
        '6dc6ac3e4cbc336c04be2555788ed53d19c5475dafe27f6d426fdb687d1d89cc19107bfee927e216ef2513a1307d4f0df563e64a7d7ac7d7640afcf45163e93b'
        '3cee832e1447521ec10e4217e8da4833f72ea73661780d2d519148aefc7f5ad12e19f079eea2f152c25907e3269d4fbe340ec696c3456a2874d5129b607d2ec5'
        '24d0d654cccac39eea7fdcf1ed23fe7a5755dde7c0ebe6e5a60465ef546485b1caa9ca4f3a9c1076b2cb25b7949a1881ff823c13629ee79016727adcf8e74cf2'
        '45989cba16c5c75e2350ec185e4a0e86ed4f7646e8a612f6e1d1ef15c9a46a7048e1f47508440f549a2c1f154cdee45d30664de5a92acadae724e58995f0fa32'
        'fc297826f880bcbf84243020009d5b8bdd224d1cd6a6cd4ad15c4124738211fe24a35020f366204b2575f7b758d6ca09e5a4dc99b0739432a94f397dc9c28fe7'
        'e4d3754d5974c627a7e4ca83b28623d7e5d935dc2c5d9bca673e73e5c3cfdd145ce56f6ab0e6111901962429cac609a88e8640f22520d60d5845ec7f69186783'
        'a3b94c7ff4a56541081171845a90c96529f1dbf79eed86ab6632e33ce596ffa87544695c67090f994b84484470d802c516691ead121d0a55e118ecb2db8b9a0b'
        'eb3a9bcc1ee5bac4765f9849821f352f3492787738b45dc6bc1e6be9872dea4ac5d8d2704cd613920f786bb58e804b6f5ff3bd909274443dad8806647451a352'
        'c1669249031e22f5f2f6830e829cc9d487e186bbc91495378e8f57ed46cc5d7c688771825ab548ac35d8cb860bfa8cb297bee9c67eab24b2619b560eb976a749'
        'b057f8d4a7c4b2a1165777fbb6d1cbe09b9a957990962774f5ce3429154d36c9027cb8bd25ca0cdd3384cfcc8467c29a1a4989b4db943f4142504ca186219b42'
        'f599659aa13cdd1368e33b9365032bc227d48b86d943d45d249db4a4f7ea2009f71ce529b6638a6c5d92c64b96e12333fa1847348a5d69107ec5ab4321de30dc'
        '1a3f4adcc7e1f822f8b9686c6653fe7eb41029bebd79f662bc919323451194a64f009035fd265616de9b4a1ca4f01ed8b1cd837afcd4912732f01cb42600f16f'
        '2a776e358a6d722fcdc8a049a5b3e72840f3dbe20b153f9bc3511550ed603d8cc5753952b88ce76651c9d23c73db625801a30c00d155d3efc32451fd0a69f57f'
        '45956586f48ccd2e9a13b978347d1a8684e1e8283ada578223c17c2831af45d690fcfc32abbc02121bff271862f7a8925405cc53f71db405878869244cbff013'
        '95dee6e7a69029c69fbd7136f3f650141380b84c4b8dc18bde982e0804e467186af82ee2dc20057acbf55f7086745df3e1927e1b75a6a701c1e762be780237c2'
        'ae3f6e0046577c12cee089a79e44de12eb6fb0d0e4e58cb82387e762e16b46e7de044c9f6f2d350678af500bb2be88f72b0df6081f40fd65106b00fa3d5fbfb2'
        'f27f6f78f5e835752bfff1abdee59c2c731a6e20b9e592a43fa1d1d9130ee446658acbdb4dd65ca8d0214abc6affeaaa499ab134f9361d892ee723a13e690cb4'
        '75c2c40a7e83c05e100fc49f479f15eeeb19efb736fa6c3a4239060a1571a6b1188aeba95b5c1c1a587c753c0a006fcd9ba6213cb85e3f9c10070a05bc077ddd'
        '8e9b705959fc0b9d21b76a8d7b4aaf2294d13cf7bb84afbc8af114ef072ed4f1d592936d64afc824da3c9ff7786ef2601c8130d375ec342942adcde59e5fc85f'
        '6dda09bca0dfc245ff2c4790e36784230e924fd77612f8bcf394539dade5bdf99e4976813279c55004596e3fbc702804477fc70466c7004706e209470dca718b'
        '86ab1b315335ddede94baa85a46a704b4a1c9c6b379575703cab67703524d09289d09a178f09ef9e5109ef214717feba0cc9bd789deb35ebddd5a1ed2dd9f1be'
        '7b7f854dcad3e377991089af1978e1881af21f0c44c85681c2ae176ccd7b072a3995a7b3ca7b1b71bd09e5af9e6b0611adf7906d72d7aa330939e2a7a5efe43a'
        '29d67c943730a12d002b3cd5e7694c9d83acd36dad78c87c234134e05d922bc91c5a5381eed0f95211d7c0c5a4910f8c224944665e94b6524abc69df0110a923'
        '02c82eadb52902632d8a07b0c427740fd51f03313d0ae72e1b494093d65215046ee49701b5b2c8e5186e62586ed4c876893c96006e532fe2027e0163a709c030'
        'c17325350ce6a9cf87efa3c72a04faf2ca8ceab41262a9f2033700d4cfa4280802a06da0c08a855b1fb4823133d9af9985804f42080ed3e76148c8301b647e89'
        'e8ec4db407f84e5dae8bf16e8964b54574c4a7e9475af15e6d8c7cf9eb26cfad9c80c42e3011eacf8cda183af97d34df6f1842545d0705fc864de3389b5fc780'
        '38f3420820a9f70eee87ab423503c2de5bd4b91b559c1ece8afec01c957604df2811313744b40e457108aea09e0b0e99c64aaa9d212927a444d30279d15574a6'
        'b4e154fd8703d7239246076c54e7a8c4f04ff620f4a4835336f07529918f20c123e5edcf8e870b4ada575b635790512450c462e0f05bf8bcc82b15dc2f51099c'
        'd556c2c72acbf777f2e348b90afca21f89c2baa34e1b9662fa0f98401d2c031d03c3db271184a57f0f45cbf5711847db7d696a2725fef2bcb6a95d4a385899c7'
        '239e5498cb0cf1ae0b2d3a075a37d37b003b68e46f4cfbe5d0c2dd5f8e437e6e087b0c1fb4843a4546b1aaf45fbcd3bb3723fdd0ac23fb006a61428e50a3c7f7'
        'bba8b89b8ba549138bf4bccd02d8ec33870f7c8dc3fd1dc7caea0e15251d3c4f58fb0fb813b562b2a1ad81a2543765f6dbf8071b48244360dbf7591d2f662516'
        '917e526225a8f4fae9eb5d9d88449280b071f99e6d76d198cb8e1540b6de6283cd1d1f92c63ada4d7313cf98eed4041b6f3a1dedff087a7fed8a0b3b5f53436f'
        '5d63755a835f2e261de6182c219689522260257c9b8824716e5f9067e969cb35af0eec0aee86802f84e1e0aa336c9fbe3748c7e0a28f468ab6d5e462a8862c69'
        'cd9e2b3626f165bf9e081cbce003d967e4618d63337d48213086677efb7358ab50484f139e8142da479e299b3b8da47f3273385f5c3cf42b92919f0a0d70ca93'
        'f74efb7044b5f32bd25845cafb58b76aca6e725e3125fe22649dcd89e7e636d6bb42fdc3992b0e75439be0bbca0c9755ae4416e7756f7f7564343daf7b3916b8'
        'b06abb4fd3a0c46929f30a38adb0d492e72e521aa1bddfdf2168d00965a3668f5ef20b6dcaba3e55b77425e9b461885cd18d1e3d3b5face825f955d448a87e8e'
        '2dc7bd3fadb20d198c508e62aa37788488c2e2691d419daf729a77078963fb337dfee91981401b136045428503670159a7601097ac2c8c3247d067149935b8e4'
        '7ff2586c88a8cf9c3819fce91e1068ef8c409108b9b3ae859d1518e720863a6090b7973cec2c1606dac288421e30375390034f490d66478ab669c2dafcf6a568'
        '171056d4c1e746d417f7288d89290248b622699c25d8199ba21096963063ee664ff145874255c30b04b7dc427a9a667c1c0d1a90c9055f19ed68a214cbf442a7'
        '35d905cfe9945674c4337808552eccdd9936d7ce56d90c41f5639dbc32856049e024e8aa3ecb31814c946d54f618a9bd35163e77803ca7fcf90aa448bd10102d'
        '8eb1b5b93f7c5ba778fe9eb931cd747cadb3e275762884589a9d9dd063a09db1076ce421119d0f32bf207fda1db2772e9f4ffa8520342bcc3d6243fec4a49311'
        'b235a14f6100c81f5fd170e5a26e93b637280751ac07e3ea10ef2f6a4f3fec0497d4285fedbbea769b06699f051231411604db14430802d1d55f4b2ad3b4228d'
        '636365e1f4cda3878c863cfc83ba84ddf7f531bd9306d616639e750fe6ab6c704817c580b48b2a528251a84fa5feca4a70d1710bb785dfac22e4cfd28dd4cac6'
        '7a7d37155c4547f11cd01a797d980e4976f16583c7ffa4fca63cbf3bf6e4363607b5d00c9f901b6cb4b20ba8e31a3c1b4f5546bc80a59474bb36a3dbf8cc1f57'
        'c568d397f333ce9f4a1597c4303a076a140822d175ac458b2948ed161a58a44434732498ec14c703ed05ebc466a04b6896be82c51775848e71998013a4efda67'
        'af14461c2b05d9a06a1c5c0b73d2950ac2f22c89c3737f46d9d65b10de8424c7e5fd27ba0a5774451fc038fc207caab12f22822c8223e88bff967852e7c3cbd9'
        'fb989f8ee11448944229f9268b47ac9c645191f1cf58943837b3215dd596decf989bd023d8bf7b1444f5d3be36aa58059e86e8693d192c606d6c3fe43ec47c77'
        'aa57bc6a30118876bba2d2360383e2bb13b43738dc8d87296f7cfa53df1c19c3b2348dd1a4ffb00199a8a06a0f0dbf285edd7e33edffad02e98a9f07c29fb72d'
        'eb7caf4bc1e66f0db898e56dd98926b96b7afbf5b1a561aff75f06e93bbe0ad45f169230f0938c76d9770ce82b4895295a7c47e94b1fbd1b7a70c455dbd0ad4a'
        '72e26d6329212d2569b2bd1fce6774db88b3043e10362d5d4e4e84362e213b0c8cc294f1e0bb5a79418060594457cebdf30f75e6d78e23a9e3e0730b34e978d6'
        'f7c3635f956bd3882a0aa1dda38f620ca2d2ac2f1472b5f32ee7a07bbab5cc7ca023662bffd9038cb7162d7910382914bddfb90ee4084da44a7310844e7768be'
        '133c79765d869e533fda6b26f120abdfc6d17749ff0608453258e73e8fc60078a84a223734d50b31af1f7db44cc51a2edb40a6fac97e127a277ef702b49b03c8'
        '6be1092cf2b903eea9fca19751a0bf1caebb9be149b2375c5315ec776e2fbe0f8dfaf45106bb27f5f07a3d863baca29516bfa140552391d050444ea9fcd273d9'
        '67c9854c3ac526386d32a47382ea6092469c29ae56921fd939035e06bd3a2db4060ab6e0d7a0066b75211a97846b1e7f938031f1e17e2703b258d7f89346a24b'
        '0d31afab667717c0a490af8da91675455a5178c6607c5aa3953b9bec0c6a7adb915f028da0793a155f1f3443ad528a22c8558dd72c763c788764728e7131aab6'
        'c8e7bf349ffb0716c5e05b52f1c5b691b41fa2dced18655f181a08e40208fe556d722d2bf9dcfefcaf70bd5ae27bcfe738af6306d86db931e2ecc2658022d1d7'
        'd4942c732ae5943e18e738e061de1d76b6a763fe005a0437950a3deaa61afd94944a633375489fa6e6367e9d965af11ec2ca54f18bce6aebe99ef5125344b816'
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
        '52d35713d301522f310302200c6dc53d2b79f683002814cc39fcc0667bb1957b27f28d50d0311c07e8a558a02f617a20858d49d7cd4275d7943a69f60bb9601a')
package() {
    install -Dm0644 "$srcdir/ember_ui.py" "$pkgdir/usr/lib/$pkgname/ember_ui.py"
    install -Dm0644 "$srcdir/install_ui_flow.py" "$pkgdir/usr/lib/$pkgname/install_ui_flow.py"
    for scene in EmberSplit Glow Action; do
        install -Dm0644 "$srcdir/install-ui-$scene.qml" "$pkgdir/usr/lib/$pkgname/install_ui/$scene.qml"
    done
    install -Dm0644 "$srcdir/RELEASE_NOTES.md" "$pkgdir/usr/share/abood-appinstall/RELEASE_NOTES.md"
    install -Dm0755 "$srcdir/install.sh" "$pkgdir/usr/lib/$pkgname/appinstall-installer"
    for helper in container_backend.py container_ui.py launch_monitor.py lazy_imports.py workers.py manager.py manager_qml.py result_ui.py runtime_probe.py diagnostics_core.py diagnostics_ui.py url_install.py url_dialog.py flathub_catalog.py catalog_metadata.py catalog_artwork.py catalog_browse.py repository_catalog.py update_engine.py repository_upgrades.py portable_update.py staging.py install_engine.py recovery.py doctor.py installation_audit.py desktop_shortcuts.py icon_resolver.py release_manifest.py source_transaction.py integration.py; do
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
