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
    ['android.permission.INTERNET']);
  const build = read('build.gradle');
  assert.match(build, /gradleProperty\('tankeiDeviceLab'\)\.orNull == 'true'/);
  assert.match(build, /applicationIdSuffix = '\.alpha\.lab'/);
  assert.match(lab, /@mipmap\/launcher_alpha/);
  assert.doesNotMatch(lab, /<activity|<receiver|<provider|<service/);
});
