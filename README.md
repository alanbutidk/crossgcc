# CrossGCC

**CrossGCC** is a utility written in python with [arghandle](https://github.com/alanbutidk/arghandle)

It aims to compile `GCC 16.2.0` for windows hosts for linux targets with `glibc and musl support`

---

## How to use it

### Using uv

First, run this command: `pip install arghandle` or `uv pip install arghandle`

> [!NOTE]
> If you also want the `arghandle cli`, run `uv tool install arghandle`.

Then run `git clone https://github.com/alanbutidk/crossgcc`



### Using ppm

First, let me introduce you to `ppm`, it is a python manager cli in python.

You can get it by `git clone https://github.com/alanbutidk/ppm` and you can check the repo by clicking [here](https://github.com/alanbutidk/ppm)

Now, use `py -m ppm clone alanbutidk/crossgcc` (By `cd'ing into the cloned dir`), it will setup your dependencies, and will not need git.

---

# CLI Usage

`py -m crossgcc install-gcc -it <PATH TO INSTALL GCC>`

This will install GCC to that path (needs that dir to already exist).

`py -m crossgcc build-gcc -tkn` will take a token, and build gcc on your account (needs 1 hr of time and a github account+token).

---

## LICENSE

Uses GPLv3+ license.


