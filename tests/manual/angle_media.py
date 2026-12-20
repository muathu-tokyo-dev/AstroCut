"""Small P-68 camera fixture with encoded picture numbers and periodic tone bursts."""
import wave
import cv2
import numpy as np
from editor import ffmpeg_utils as fu


def source(s,media,name,cam,seconds=4):
    p=s.project
    # Independent camera colour and 7 binary frame bits in the top strip.
    # Camera-specific motion and tone, a 20 ms burst 250 ms into each second.
    path=media/(name+".mov")
    wav=media/(name+".wav")
    t=np.arange(seconds*48000)/48000.
    samples=(np.sin(2*np.pi*(440+220*cam)*t)*np.where((t%1>=.25)&(t%1<.27),18000,1400))
    with wave.open(str(wav),"wb") as stream:
        stream.setparams((1,2,48000,0,"NONE",""))
        stream.writeframes(samples.astype("<i2").tobytes())
    raw=media/(name+".avi")
    enc=cv2.VideoWriter(str(raw),cv2.VideoWriter_fourcc(*"MJPG"),p.fps,(p.width,p.height))
    assert enc.isOpened()
    for n in range(round(seconds*p.fps)):
        frame=np.full((p.height,p.width,3),32,np.uint8)
        frame[:,:,cam]=170
        for bit in range(7):
            frame[4:20,6+bit*20:22+bit*20]=245 if n>>bit&1 else 8
        x=16+(n*(cam+1)*2)%(p.width-32)
        cv2.circle(frame,(x,p.height//2),10,(240,240,240),-1)
        enc.write(frame)
    enc.release()
    fu.run([fu.FFMPEG,"-v","error","-y","-i",str(raw),"-i",str(wav),"-c:v","libx264",
            "-pix_fmt","yuv420p","-crf","12","-c:a","pcm_s16le",str(path)],check=True)
    s.ensure_media(str(path))
    return str(path)
