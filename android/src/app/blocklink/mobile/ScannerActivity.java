package app.blocklink.mobile;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.hardware.Camera;
import android.os.Bundle;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.Gravity;
import android.widget.FrameLayout;
import android.widget.TextView;
import android.widget.Toast;

import com.google.zxing.BinaryBitmap;
import com.google.zxing.PlanarYUVLuminanceSource;
import com.google.zxing.ReaderException;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;

import java.util.List;

@SuppressWarnings("deprecation")
public final class ScannerActivity extends Activity implements SurfaceHolder.Callback {
    private SurfaceHolder surface;
    private Camera camera;
    private boolean resumed;
    private boolean hasSurface;
    private boolean done;
    private long lastFrame;
    private final QRCodeReader reader = new QRCodeReader();

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        FrameLayout frame = new FrameLayout(this);
        frame.setBackgroundColor(MainActivity.BACKGROUND);
        SurfaceView preview = new SurfaceView(this);
        frame.addView(preview, new FrameLayout.LayoutParams(-1, -1));
        surface = preview.getHolder();
        surface.addCallback(this);
        TextView hint = new TextView(this);
        hint.setText("将摄像头对准房主的邀请二维码");
        hint.setTextColor(MainActivity.TEXT);
        hint.setBackgroundColor(MainActivity.BACKGROUND);
        hint.setGravity(Gravity.CENTER);
        hint.setTextSize(16);
        hint.setPadding(14, 24, 14, 24);
        frame.addView(hint, new FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM));
        setContentView(frame);
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.CAMERA}, 1);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        resumed = true;
        startIfReady();
    }

    @Override
    protected void onPause() {
        resumed = false;
        stopCamera();
        super.onPause();
    }

    @Override
    public void surfaceCreated(SurfaceHolder holder) {
        hasSurface = true;
        startIfReady();
    }

    @Override public void surfaceChanged(SurfaceHolder holder, int format, int width, int height) {}

    @Override
    public void surfaceDestroyed(SurfaceHolder holder) {
        hasSurface = false;
        stopCamera();
    }

    @Override
    public void onRequestPermissionsResult(int request, String[] permissions, int[] result) {
        super.onRequestPermissionsResult(request, permissions, result);
        if (result.length == 0 || result[0] != PackageManager.PERMISSION_GRANTED) {
            Toast.makeText(this, "可以返回并粘贴邀请链接。", Toast.LENGTH_LONG).show();
            finish();
        } else {
            startIfReady();
        }
    }

    private void startIfReady() {
        if (!resumed || !hasSurface || done || camera != null ||
            checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            return;
        }
        try {
            camera = Camera.open();
            if (camera == null) throw new IllegalStateException();
            Camera.Parameters parameters = camera.getParameters();
            List<String> focus = parameters.getSupportedFocusModes();
            if (focus != null && focus.contains(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE)) {
                parameters.setFocusMode(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE);
            }
            camera.setParameters(parameters);
            camera.setDisplayOrientation(90);
            camera.setPreviewDisplay(surface);
            Camera.Size size = camera.getParameters().getPreviewSize();
            camera.setPreviewCallback((bytes, source) -> scan(bytes, size.width, size.height));
            camera.startPreview();
        } catch (Exception error) {
            stopCamera();
            Toast.makeText(this, "摄像头无法启动，可以粘贴邀请链接。", Toast.LENGTH_LONG).show();
            finish();
        }
    }

    private void stopCamera() {
        Camera previous = camera;
        camera = null;
        if (previous != null) {
            previous.setPreviewCallback(null);
            previous.stopPreview();
            previous.release();
        }
    }

    private void scan(byte[] bytes, int width, int height) {
        long now = android.os.SystemClock.elapsedRealtime();
        if (done || bytes == null || bytes.length < width * height || now - lastFrame < 190) {
            return;
        }
        lastFrame = now;
        PlanarYUVLuminanceSource image = new PlanarYUVLuminanceSource(bytes, width, height,
            0, 0, width, height, false);
        try {
            String text = reader.decode(new BinaryBitmap(new HybridBinarizer(image))).getText();
            try {
                Room.invite(text);
            } catch (Exception invalid) {
                Toast.makeText(this, "请扫描方块联机房间邀请。", Toast.LENGTH_SHORT).show();
                lastFrame = now + 1200;
                return;
            }
            done = true;
            setResult(RESULT_OK, new Intent().putExtra("invite", text));
            finish();
        } catch (ReaderException ignored) {
            // The QR code may be out of frame or blurred.
        }
    }
}
