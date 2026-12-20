import { useEffect, useRef, useState } from 'react';
import {
  apiUrl,
  demoAuth,
  getAccessToken,
  requestBlob,
} from '../../services/api.js';

export default function ApiImage({ path, onError, ...props }) {
  const [image, setImage] = useState(null);
  const errorHandler = useRef(onError);
  errorHandler.current = onError;
  const token = getAccessToken();

  useEffect(() => {
    if (!demoAuth) return;
    let active = true;
    let url;
    requestBlob(path)
      .then((blob) => {
        if (!active) return;
        url = URL.createObjectURL(blob);
        setImage({ path, url });
      })
      .catch(() => {
        if (active) errorHandler.current?.();
      });
    return () => {
      active = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [path, token]);

  const src = demoAuth
    ? image?.path === path
      ? image.url
      : undefined
    : apiUrl(path);
  return <img {...props} src={src} onError={onError} />;
}
