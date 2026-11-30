from drawio_lib import *
d = Diagram("01_etats_ucos")
W, H = 92, 34
def state(x, y, name):
    d.box(x, y, W, H, name, fill=STATE[name], fs=11, bold=True, color="#ffffff")
def lab(x, y, w, lines, align="center", color=P.INK, fs=8.5):
    d.text(x, y, w, 11.5 * len(lines), "<br>".join(lines), fs=fs, mono=True, color=color, align=align)

dy = 16
yR = 130 + dy
state(8, yR, "DORMANT"); state(198, yR, "READY"); d.box(448, yR, 108, H, "RUNNING", fill=STATE["RUNNING"], fs=11, bold=True, color="#fff")
state(318, 22 + dy - 16, "WAITING"); d.box(448, 250 + dy, 108, H, "ISR", fill=STATE["ISR"], fs=11, bold=True, color="#fff")
yc = yR + H / 2
# DORMANT -> READY
d.arrow(8 + W, yc, 198, yc, sw=1.6); lab(100, yc - 15, 98, ["OSTaskCreate()"])
# READY <-> RUNNING
d.arrow(198 + W, yc - 7, 448, yc - 7, sw=1.6)
lab(310, yc - 50, 100, ["OSStart()", "OSIntExit()", "OS_TASK_SW()"])
d.arrow(448, yc + 8, 198 + W, yc + 8)
lab(310, yc + 10, 100, ["préemption"])
# WAITING -> READY
xw = 198 + W / 2
d.arrow(318, 22 + dy - 16 + H / 2, xw, yR, waypoints=[(xw, 22 + dy - 16 + H / 2)], sw=1.6)
lab(130, 78 + dy, xw - 136 + 130 - 130, ["OSSemPost()", "OSQPost()", "OSTimeTick()", "OSTaskResume()"], align="right")
# RUNNING -> WAITING
xr = 448 + 90
d.arrow(xr, yR, 318 + W, 22 + dy - 16 + H / 2, waypoints=[(xr, 22 + dy - 16 + H / 2)])
lab(xr - 100, 62 + dy, 96, ["OSSemPend()", "OSQPend()", "OSTimeDly()", "OSTaskSuspend()"], align="right")
# RUNNING <-> ISR
xu, xd = 448 + 74, 448 + 98
d.arrow(xd, yR + H, xd, 250 + dy)
d.arrow(xu, 250 + dy, xu, yR + H)
lab(xu - 96, yR + H + 28, 92, ["OSIntExit()"], align="right")
lab(xd + 5, yR + H + 28, 70, ["interruption"], align="left", color=STATE["ISR"])
# deletions (red)
R = P.BAD
d.arrow(318 + W / 2, 22 + dy - 16, 8 + W / 2, yR, color=R, waypoints=[(318 + W / 2, 4), (8 + W / 2, 4)])
lab(110, 6, 100, ["OSTaskDel()"], color=R)
d.arrow(198 + 30, yR + H, 8 + 70, yR + H, color=R, waypoints=[(198 + 30, yR + H + 26), (8 + 70, yR + H + 26)])
lab(100, yR + H + 28, 100, ["OSTaskDel()"], color=R)
d.arrow(448 + 8, yR + H, 8 + 20, yR + H, color=R, waypoints=[(448 + 8, yR + H + 70), (8 + 20, yR + H + 70)])
lab(180, yR + H + 72, 100, ["OSTaskDel()"], color=R)
d.save()
