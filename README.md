# reach-poe4-simulator

Reach Technology **RT-PoE4N**(24 口 PoE 测试仪)串口命令行模拟器。依据
[Reach PoE4N Tester Manual 1.3](https://download.reachtech.com/test_products/PoE4/docs/Reach%20PoE4N%20Manual%20V1_3.pdf)
(第 6 节命令参考、附录 A 错误信息、附录 B 测试流程)实现,用于在没有硬件时开发和测试产线 PoE 测试脚本。

- 提示符 `RT-PoE4>`(可用 `hostname` 修改),命令以 `CR`(0x0D)结束,字符回显(全双工)
- 24 口,`pN`(1..24)端口前缀 / `gM`(1..3,每组 8 口)组前缀,无前缀 = 全部 24 口
- 命令:`help ?`、`version`、`errors`、`hostname`、`baud`、`echo`、`*boot`、`cal`、`cap`、`class`、
  `upoe`、`connect`、`detect`、`ext`、`meas2`、`reset`、`set`、`status`、`temp`
  (可选:`short`、`set … mps`)
- 串口以 **TCP 端口** 和/或 **伪终端 (pty)** 暴露;纯 Python 3 标准库,无第三方依赖
- 安装方式:**deb 包**(Ubuntu 20.04+,含 systemd 服务)或 **Dockerfile**

## 快速开始(不安装,直接从源码运行)

```bash
cd reach-poe4-simulator
PYTHONPATH=src python3 -m poe4sim --pty            # TCP 127.0.0.1:7001 + pty /tmp/ttyPOE4
```

### 连接

TCP(命令必须以 CR 结束;`nc` 默认只发 LF,请加 `-C` 发 CRLF,或用 `--lf-terminates` 启动模拟器):

```text
$ nc -C 127.0.0.1 7001
(回车)
RT-PoE4>
p1 reset
:p1 reset
RT-PoE4>p1 conn on
:p1 Connect Sig 1
RT-PoE4>p1 det ok
:p1 det ok
RT-PoE4>p1 cl 4
:p1 class 4
RT-PoE4>p1 set 600
:p1 600mA
RT-PoE4>p1 status
:p1 PWR 1, PWR2 0
RT-PoE4>p1 meas2
:p1 50.5V, 0.0V
RT-PoE4>p1 set 660
:p1 660mA
RT-PoE4>p1 status
:p1 PWR 0, PWR2 0
```

(上面是 `nc -C` 交互;输入的字符由模拟器回显,所以真实屏幕上命令和提示符在同一行。)

伪终端(行为等同真实串口,`/tmp/ttyPOE4` 是指向 `/dev/pts/N` 的符号链接):

```bash
picocom -b 9600 /tmp/ttyPOE4          # 或 screen /tmp/ttyPOE4 9600
```

pyserial / pexpect 脚本:

```python
import serial                                        # pip install pyserial
port = serial.serial_for_url("socket://127.0.0.1:7001", timeout=2)   # TCP
# port = serial.Serial("/tmp/ttyPOE4", 9600, timeout=2)               # pty
port.write(b"p1 meas2\r")
print(port.read_until(b"RT-PoE4>").decode())
```

### 命令行选项

| 选项 | 说明 |
| --- | --- |
| `--bind ADDR` / `--port N` | TCP 监听地址/端口,默认 `127.0.0.1:7001` |
| `--no-tcp` | 不开 TCP 端口(此时必须带 `--pty`) |
| `--pty [LINK]` | 创建 pty 并建立符号链接,默认 `/tmp/ttyPOE4` |
| `--pty-mode OCTAL` | 修改 pty 从设备权限,如 `666` |
| `--greeting none\|prompt\|banner` | 新连接收到什么;默认 `none`(与真实串口一致,按回车才出提示符) |
| `--lf-terminates` | 同时把单独的 LF 当作命令结束符(便于 `nc`/telnet) |
| `--raw-eol` | 严格使用手册 printf 中的行尾(`\n` / `\r\n` / `\n\r`),默认统一为 `\r\n` |
| `--calibration-time SEC` | `*boot` 自校准耗时,真机约 10 秒,默认 0 |
| `--pse-profile at\|upoe` | 对端 PSE:`at`=仅主线对供电(默认);`upoe`=四对线都能供电 |
| `--enable-optional-commands` | 启用手册中"通常不提供"的 `short`、`set … mps` |
| `--config FILE` | JSON 配置每个端口的 PSE/故障,见 [`examples/config.json`](examples/config.json) |
| `--state-file FILE` | 持久化 `baud`(手册:跨掉电保持);不指定则不落盘 |
| `-v` / `-vv` | 日志(连接 / 收发字节) |

### 端口配置文件

```json
{
  "ambient_c": 25.0,
  "pse_defaults": {"voltage": 50.5, "alt_capable": false},
  "ports": {
    "3":  {"cal_fail": true},
    "5":  {"present": false},
    "7":  {"voltage": 53.0, "negative_polarity": true},
    "9":  {"alt_capable": true, "alt_voltage": 52.0},
    "12": {"over_temp": true}
  }
}
```

端口键:`present`(对端有无 PSE)、`voltage`/`alt_voltage`、`alt_capable`(PSE 能否在备用线对供电,UPoE)、
`negative_polarity`、`trip_scale`(过载阈值倍率)、`cal_fail`(开机自校准失败,`set`/`class` 报
`! run calibration first`)、`over_temp`(`status` 报过温关断)。
顶层键:`calibration_time`、`ambient_c`、`optional_commands`、`line_card_mismatch`、
`set_limit_single_pair`(880)、`set_limit_dual_pair`(1400)、`state_file`。

## 安装

### deb 包(Ubuntu / Debian)

```bash
packaging/build-deb.sh            # 生成 build/reach-poe4-simulator_1.0.0_all.deb(只需 dpkg-deb)
sudo apt install ./build/reach-poe4-simulator_1.0.0_all.deb

reach-poe4-simulator --pty        # 前台运行
# 或作为服务(默认 TCP 127.0.0.1:7001,pty /run/reach-poe4-simulator/ttyPOE4):
sudo systemctl enable --now reach-poe4-simulator
sudoedit /etc/default/reach-poe4-simulator   # 修改 OPTS,然后 systemctl restart
```

包内容:`/usr/bin/reach-poe4-simulator`、`/usr/lib/python3/dist-packages/poe4sim/`、
`/lib/systemd/system/reach-poe4-simulator.service`(DynamicUser,不会自动启用)、
`/etc/default/reach-poe4-simulator`(conffile)、`/usr/share/doc/reach-poe4-simulator/`。
依赖仅 `python3 (>= 3.8)`。

### Docker

```bash
docker build -t reach-poe4-simulator .            # 先在构建阶段打 deb,再像真机一样安装
docker run --rm -p 7001:7001 reach-poe4-simulator
nc -C 127.0.0.1 7001

# 自定义参数(CMD 之后的参数传给模拟器)
docker run --rm -p 7001:7001 -v $PWD/examples:/cfg reach-poe4-simulator \
    --bind 0.0.0.0 --port 7001 --config /cfg/config.json --pse-profile upoe
# pty 模式:容器内 `docker exec -it <id> picocom /tmp/ttyPOE4`(加 --pty 启动)
```

镜像以非 root 用户运行,`baud` 保存在卷 `/var/lib/reach-poe4-simulator`。

## 测试

```bash
make test        # = PYTHONPATH=src python3 -m unittest discover -v -s tests -t .
```

`tests/` 共 116 个用例(标准库 `unittest`):命令解析与缩写、各命令响应格式、
错误信息、错误标志、PSE/过载模型(对应附录 B 流程)、行编辑与回显、
TCP 与 pty 传输(含 `*boot` 期间丢弃输入)、命令行进程冒烟测试。

## 命令速查(与手册对应)

| 命令 | 响应(手册格式) |
| --- | --- |
| `help` / `he` / `?` | 命令列表(格式手册未规定) |
| `vers[ion]` | `Reach PoE Tester Model RT-PoE4N/24 PN 53-0003-11 Rev A 01 SW 1.02 06/26/2014 Copyright (C) 2005-2014 by Reach Technology Inc.` |
| `err[ors]` | `1 - one or more errors have occurred; error flag reset` / `0 - no errors have occurred` |
| `host[name] NAME` | 无输出,提示符变为 `NAME>`(≤31 字符) |
| `baud RATE` | `Console baud set to %lu. Cycle power or issue *boot to effect change.`(9600/19200/38400/57600/115200) |
| `echo TEXT` | `TEXT` |
| `*boot` | 版本串、`Calibrating all ports..`、`:pN Autocal OK`×24、空行、提示符 |
| `cal` | `:pN Autocal OK` / `!pN Autocal FAIL` |
| `cap [on\|off]` | `:pN cap 0\|1` |
| `cl[ass] [0-4]` | `:pN class C` |
| `upoe [on\|off\|m,a]` | `:pN upoe S` |
| `conn[ect] [on\|off\|m,a]` | `:pN Connect Sig S` |
| `det[ect] [ok\|hi]` | `:pN det ok\|hi` |
| `ext[ernal] [on\|off]` | `:pN Ext Ref S` |
| `meas2` | `:pN 50.5V, 0.0V` |
| `res[et]` | `:pN reset` |
| `set MA` | `:pN 350mA` / `:pN 10mA (min)` |
| `st[atus]` | `:pN PWR 1, PWR2 0` |
| `temp` | `:pN temp 25.0C`(手册 1.3 无此命令,见假设) |
| `sh[ort] [on\|off]`、`set MA mps ON OFF` | 需 `--enable-optional-commands` |

错误信息:`!Syntax error`、`! invalid port value`、`! invalid group value`、`! run calibration first`、
`! invalid class value`、`! Error: set limit is 880mA`、`!pN Autocal FAIL`、`! unsupported baud rate`、
`! invalid arguments`。任何以 `!` 开头的输出都会置位错误标志,由 `errors` 读取并清除。

## 假设与手册不明确之处

手册没有明确规定、由本模拟器自行假设的行为(均可在 `src/poe4sim/device.py` 中调整):

**命令语法**

1. 提示符严格为 `RT-PoE4>`(后面无空格)。附录 A.1 写的是 `RT-PoE4N>`,与第 6 节和需求不一致,取 `RT-PoE4>`。
2. `*baud`/`*echo`/`*boot` 前面的 `*` 在手册里像是排版标记。`*boot` 在正文多处出现,故这三个命令
   带不带 `*` 都接受;`baudrate 19200`(手册示例)与 `baud` 等价。
3. 命令不区分大小写(附录 B 出现 `Meas2`),`echo`/`hostname` 的参数保留大小写。缩写只允许手册方括号标出的
   最短形式(`he`、`vers`、`err`、`host`、`cl`、`conn`、`det`、`ext`、`res`、`sh`、`st`);`cap`/`cal`/`set`/`upoe`/`meas2`/`temp` 须写全。
4. 参数用 `[]` 标注,假定省略参数表示"查询当前值",响应格式与设置时相同(`set` 除外,必须带数值)。
5. 一行一条命令。附录 B 表格里 `reset connect on` 是依次发出的多条命令,不是一行;多余参数报 `! invalid arguments`。
6. 错误归类:未知命令、只有前缀没有命令、端口前缀用于全局命令(如 `p1 version`)→ `!Syntax error`;
   参数值/个数不对 → `! invalid arguments`;`class` 参数非 0..4(含非数字)→ `! invalid class value`;
   `baud` 参数不在列表(含非数字)→ `! unsupported baud rate`。端口前缀非法优先于命令错误。
7. 参数类错误(含 `! run calibration first`、`! Error: set limit is …`)每条命令只报一次,且不修改任何端口。
8. `errors` 本身不置错误标志;`echo !x` 之类的普通输出不置位;开机自校准失败会使标志为 1。

**串口行为**

9. 手册的 printf 行尾混用 `\n`、`\r\n`、`\n\r`。默认全部输出为 `\r\n`;`--raw-eol` 可逐字照搬。
10. 收到 CR 时回显 `\r\n` 再输出结果;退格(0x08/0x7F)回显 `\b \b`;单独的 LF 被忽略;
    一行超过 255 字符报 `!Syntax error`;校准期间(`--calibration-time`)收到的输入被丢弃(手册:不支持命令缓冲)。
11. 新连接默认不发送任何内容(真实串口行为);空行回车得到一个提示符。多个 TCP 客户端共享同一台设备状态。
12. `*boot` 恢复上电状态:所有端口复位、错误标志清零、提示符恢复 `RT-PoE4>`、挂起的波特率生效。
    手册只说 `baud` 跨掉电保持,所以主机名不持久化,波特率仅在给定 `--state-file` 时落盘。
    波特率只做记录,不影响 TCP/pty 的实际速率。
13. 开机/`*boot` 输出顺序:版本串、`Calibrating all ports..`、24 行 `Autocal`、空行、提示符;耗时默认 0。
14. `hostname` 不带参数时打印当前名字;成功时无输出;含空白或超过 31 字符报 `! invalid arguments`。
    `echo` 不带文本输出空行。`help` 的文本、`temp` 命令(手册 1.3 没有)的输出格式均为自行设计。
15. `version` 在 `line_card_mismatch` 配置下输出 `!Reach PoE Tester line card firmware versions are inconsistent`(手册只写了 `!Reach PoE Tester...`)。
16. `short` 与 `set … mps`("not typically available")默认关闭,此时按未知命令处理(`!Syntax error`)。

**端口/电气模型**(手册没有对端 PSE 的描述,以下为模拟约定)

17. `reset` 把端口恢复为:`connect 0,0`、`detect hi`(无效签名)、`class 0`、`cap off`、`ext off`、`upoe off`、负载最小值。
    手册没写默认 detect;选 `hi` 是因为附录 B 每次都显式 `detect ok`。
18. `upoe on` 表示需要双线对 power-good 才解除 100mA 限制,`off` 表示只需主线对,`m,a` 表示逐对指定;
    它只影响这 100mA 限制,不影响 `set` 上限。`connect`/`upoe` 的逗号形式回显用户输入的形式(如 `0,1`),`on/off` 回显 `1/0`。
19. `set`:小于 10mA 取 10mA 并回显 `(min)`("5mA 保证 <5mA,10mA 保证 >10mA")。
    手册对上限自相矛盾(正文"≥1400mA 报错",错误表"limit is 880mA"),折中为:
    主/备两对线都 connect 时 ≥1400 报错(提示 1400mA),否则 >880 报错(提示 880mA)。
20. PSE 供电条件:对应线对已 `connect`、`detect ok`、`cap off`,且无短路/过温。默认对端是 802.3at 两线对 PSE,
    只给主线对供电、50.5V(与手册示例 `:p1 50.5V, 0.0V` 一致),因此 `PWR2`/备用线电压为 0;
    要模拟 UPoE 用 `--pse-profile upoe` 或端口配置 `alt_capable`。`meas2` 未供电时为 `0.0V`。
21. 过载:`set` 总电流超过 PSE 阈值(class 0/3:375mA,class 1:100,class 2:175,class 4:630,
    两对线都供电时翻倍)则该端口断电并锁存,直到该端口断开/`reset`/签名失效。阈值取值使附录 B.4–B.6
    的 350/390、600/660、1200/1320 流程得到手册描述的结果。
22. `status` 的过温附加行格式手册未给出,采用 `!pN over temperature, port shut down`(同时置错误标志)。
    `temp` 为同组 8 口的散热器温度:环境温度 + 0.005°C/mA × 该组已供电端口负载之和(纯模拟值)。
23. `ext`、风扇、LED、端口间数据通路只记录/回显状态,不模拟实际数据转发。

## 说明

- 手册原文 PDF 在撰写环境里无法直接下载(`download.reachtech.com` 无法解析),实现依据的是该 PDF 的全文文本副本
  (V1.3,2017-04-14);图片(面板照片、框图)中的信息未能参考。
- 本项目是依据公开手册编写的独立模拟器,与 Reach Technology / Novanta 无关;代码以 MIT 协议提供(见 `packaging/debian/copyright`)。
