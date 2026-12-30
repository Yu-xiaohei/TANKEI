import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

const app = new URL('../apps/controlled/', import.meta.url);
const read = path => readFileSync(new URL(path, app), 'utf8');

test('A-11：模拟器联网包单独启用，不给常规被控端引入网络权限', () => {
  for (const variant of ['main', 'debug']) {
    assert.doesNotMatch(read(`src/${variant}/AndroidManifest.xml`), /uses-permission/);
  }
  const lab = read('src/lab/AndroidManifest.xml');
  assert.match(lab, /android:usesCleartextTraffic="false"/);
  assert.deepEqual([...lab.matchAll(/<uses-permission android:name="([^"]+)"/g)].map(m => m[1]),
    ['android.permission.INTERNET', 'android.permission.CAMERA']);
  assert.match(lab, /android:name="android.hardware.camera.any" android:required="false"/);
  const build = read('build.gradle');
  assert.match(build, /gradleProperty\('tankeiDeviceLab'\)\.orNull == 'true'/);
  assert.match(build, /applicationIdSuffix = '\.alpha\.lab'/);
  assert.match(lab, /@mipmap\/launcher_alpha/);
  assert.doesNotMatch(lab, /<activity|<receiver|<provider|<service/);
});

test('A-11：配对仅在 Lab 声明，离开页面不保存配对码与核对指纹', () => {
  assert.match(read('src/lab/AndroidManifest.xml'), /android:name="\.LabApplication"/);
  const form = read('src/lab/res/layout/pairing.xml');
  for (const field of ['invitation', 'fingerprint']) {
    const node = form.match(new RegExp(`<\\w+[^>]*android:id="@\\+id/${field}"[^>]*/>`))?.[0] || '';
    assert.match(node, /android:saveEnabled="false"/);
    assert.match(node, /android:importantForAutofill="no"/);
    assert.match(node, /android:importantForContentCapture="no"/);
  }
  assert.match(form, /android:imeOptions="[^"]*flagNoPersonalizedLearning/);
  assert.match(form, /android:inputType="textPassword"/);
});
