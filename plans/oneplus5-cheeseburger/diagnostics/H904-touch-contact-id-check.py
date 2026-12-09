#!/usr/bin/env python3
"""Static gate for H904 stable touch contact identity and orientation."""

from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "drivers/NativeTouchSyna/NativeTouchSyna.cpp"
REFERENCE = (Path(r"E:/WindowsData/Project/ios/main-route/display-first-frame/"
                  "tmp/dinnerabc-reference-20261203/package/BoardRuntime/"
                  "SynapticsRMI4.h"))


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> None:
    text = SOURCE.read_text(encoding="utf-8")
    require("native_touch_transform=0;" in text,
            "DinnerABC-verified identity transform is not the default")
    require("uint32_t maxX=native_touch_max_x,maxY=native_touch_max_y,transform=0;" in text,
            "runtime transform fallback is not 0")
    require("const uint8_t *r=buf+i*8;unsigned status=r[0];" in text,
            "F12 data does not start at byte zero")
    require("if(status!=1u)continue;" in text,
            "contact validity is not the reference status==1 rule")
    require("native_touch_ids[cnt]=int(i+1);" in text,
            "contact id is not the stable RMI slot")
    require("int(status>>5)" not in text,
            "status bits are still used as contact id")
    require("status0=%02x id0=%d" in text,
            "bounded touch row does not expose stable id")
    require(text.count("NATIVE_H904_TOUCH_ID:") == 1,
            "H904 runtime marker is not unique")
    hid = (ROOT / "drivers/NativeHidInput/NativeHidInput.cpp").read_text(encoding="utf-8")
    require("native_touch_max_x" in text and "native_touch_max_y" in text,
            "physical coordinate domain is not published")
    require("native_touch_max_x,__ATOMIC_ACQUIRE" in hid and
            "native_touch_max_y,__ATOMIC_ACQUIRE" in hid,
            "HID normalization does not use the physical maxima")
    require(hid.count("NATIVE_H911_TOUCH_DOMAIN:") == 1,
            "H911 physical-domain marker is not unique")
    require("120*65536/1919" in hid,
            "H912 vertical edge activation band is not 120 pixels")
    require(hid.count("NATIVE_H912_EDGE_ZONE:") == 1 and
            hid.count("NATIVE_H912_EDGE_CONTACT:") == 1,
            "H912 edge diagnostics are not unique")
    require("if(device)device->setTouchEnabled();return device;" in hid,
            "H914 did not restore the working combined touch service")
    require(hid.count("NATIVE_H914_TOUCH_SERVICE:") == 1,
            "H914 touch-service marker is not unique")
    require(hid.count("NATIVE_H914_EDGE_MASK:") == 1,
            "H914 edge-mask readback marker is not unique")
    require(text.count("NATIVE_H906_TOUCH_MAP:") == 1,
            "H906 touch-domain/orientation marker is not unique")
    require("d->timer->setTimeoutMS(8);" in text,
            "touch polling interval is not 8 ms")
    require(text.count("NATIVE_H910_TOUCH_LAYOUT:") == 1,
            "H910 data-layout/rate marker is not unique")
    if REFERENCE.is_file():
        reference = REFERENCE.read_text(encoding="utf-8")
        require("if(o[0]!=1)continue;" in reference,
                "reference decoder no longer requires a present contact")
        require("f.id[j]=i+1;" in reference,
                "reference no longer uses stable object slots")
    print("H904 stable touch contact-id static gate: PASS")
    print("default transform: 0")
    print("touch polling: 8 ms target")
    print("F12 data offset: 0; status: 1")
    print("vertical edge activation: 120 px")
    print("touch service: keyboard+touch working path")
    print("touch edge mask: readback enabled")
    print("validity mask: 0x03")
    print("contact id: object slot + 1")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as error:
        sys.exit(f"H904 stable touch contact-id static gate: FAIL: {error}")
