# patches/

## vodka-0.8.1-car-packs.patch

A change to [Vodka](https://github.com/skuza-oss/vodka), the GTA VI runner. It adds car-pack support
(`rpf_patch` in `crates/larp-hle/src/modules/dstorage.rs`): every `cars\<pack>\patches.txt` next to `vodka.exe`
lists reads of the game's archives to answer with replacement files, so a car pack can swap a car's model
without touching any game file.

Orion's **Restore car support** button (Settings, or My mods when a car pack is affected) uses it:

1. `git apply` the patch to your local Vodka source folder,
2. `cargo build --release --locked -p larp` into Orion's own build folder,
3. `git apply -R` so the source goes back exactly as your launcher left it,
4. back up your current `vodka.exe` (the last three are kept) and swap in the new one.

If the patch doesn't apply to a newer Vodka, nothing is changed.

**Vodka is a separate project** and is not included here. You need its source (an Americas Launcher build
has it), Git, and Rust. The patch was written against Vodka v0.8.1 (commit `da4549a`).

### License

Vodka is licensed under **GPL-3.0-or-later**. This patch is a modification of Vodka's source, so it is
licensed under **GPL-3.0-or-later** too (full text: [LICENSE-GPL-3.0.txt](LICENSE-GPL-3.0.txt), copied
verbatim from Vodka's repository). The rest of Orion is MIT-licensed; Orion only applies the patch and runs
the build on your PC, it does not include or distribute Vodka.

If you distribute a `vodka.exe` built with this patch, GPLv3 section 6 applies: offer the complete
corresponding source (Vodka's source plus this patch).

### Credits

The manifest format (`<archive suffix> TAB <offset hex> TAB <size> TAB <file>`) and the idea follow
VIda-LARP 1.3's `LARP_RPF_PATCH` feature; this is a port of that idea to Vodka.
