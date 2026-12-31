# Rattle and AnTT

Perch uses three folders of [anthropics/rattle](https://github.com/anthropics/rattle): `antt`, `rattle` and `x86-model`. They have 59,000 files, so they aren't in this repository.

```sh
bash upstream/fetch.sh
```

This gets commit `3237c1496` and applies [perch.patch](perch.patch). `make tools` and `make image` do it by themselves. Git checks what it gets against the commit's hash.

To change the patch, work in a clone of that repository at this commit with the patch applied, and write it anew:

```sh
git diff --binary 3237c1496 -- antt rattle x86-model > path/to/perch/upstream/perch.patch
bash upstream/fetch.sh --force
```

[CHANGES.md](../CHANGES.md) says what the patch does.
