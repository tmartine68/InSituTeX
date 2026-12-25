  if (dl) {
    fz_pixmap *pix = fz_new_pixmap_from_display_list(ps->ctx, dl, fz_identity, fz_device_gray(ps->ctx), 0);
    unsigned char digest[16];
    fz_md5_pixmap(ps->ctx, pix, digest);
    fz_drop_pixmap(ps->ctx, pix);
    printf("[\"raster\",%d,\"", ui->page);
    for (int i = 0; i < 16; i++) printf("%02x", digest[i]);
    puts("\"]");
    fflush(stdout);
  }
