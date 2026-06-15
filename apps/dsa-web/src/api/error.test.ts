import { describe, expect, it } from 'vitest';

import { parseApiError } from './error';

describe('parseApiError', () => {
  it('surfaces AlphaSift pip failure detail in the main message', () => {
    const parsed = parseApiError({
      response: {
        status: 424,
        data: {
          detail: {
            error: 'alphasift_install_failed',
            message: '自动安装 AlphaSift 失败：fatal: unable to access GitHub',
          },
        },
      },
    });

    expect(parsed.title).toBe('AlphaSift 修复安装失败');
    expect(parsed.message).toContain('fatal: unable to access GitHub');
    expect(parsed.rawMessage).toContain('fatal: unable to access GitHub');
  });
});
