import { useLayoutEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, call, onDevice, type Schema } from "../../api/client";
import { isConflict, useApiMutation } from "../../query/mutation";
import { Button, TextButton } from "../../ui/Button";
import { thisComputer } from "../../ui/computer";
import { Field, Input, useChooser } from "../../ui/Field";
import { Fields } from "../../ui/Fields";
import { Over } from "../../ui/Over";
import { useSlip } from "../../ui/Slip";
import { Trouble } from "../../ui/Trouble";

const path = "/api/v1/career/photo";

/** Read the size before decoding a potentially large compressed image. */
async function pixels(file: File) {
  const view = new DataView(await file.arrayBuffer());
  if (view.getUint32(0) === 0x89504e47 && view.getUint32(4) === 0x0d0a1a0a)
    return view.getUint32(16) * view.getUint32(20);
  if (view.getUint16(0) !== 0xffd8) throw Error();
  // JPEG frame headers start with height and width after the sample precision.
  let at = 2;
  while (view.getUint8(at++) === 0xff) {
    while (view.getUint8(at) === 0xff) at++;
    const marker = view.getUint8(at++);
    if (
      marker >= 0xc0 &&
      marker <= 0xcf &&
      ![0xc4, 0xc8, 0xcc].includes(marker)
    )
      return view.getUint16(at + 3) * view.getUint16(at + 5);
    const length = view.getUint16(at);
    if (length < 2 || marker === 0xda || marker === 0xd9) break;
    at += length;
  }
  throw Error();
}

/** Drop any color profiles and resolution chunks added by the browser's PNG encoder. */
function cropped(canvas: HTMLCanvasElement) {
  const raw = atob(canvas.toDataURL("image/png").split(",")[1]);
  let png = raw.slice(0, 8);
  for (let at = 8; at < raw.length;) {
    let length = 0;
    for (let i = at; i < at + 4; i++) length = length * 256 + raw.charCodeAt(i);
    const end = at + length + 12;
    if (["IHDR", "IDAT", "IEND"].includes(raw.slice(at + 4, at + 8)))
      png += raw.slice(at, end);
    at = end;
  }
  return btoa(png);
}

/** Only the owner's Profile reads the picture itself. */
export function Photo() {
  const [open, setOpen] = useState<Schema<"ProfilePhoto">>();
  const photo = useQuery({
    queryKey: ["career", "photo"],
    gcTime: 0,
    queryFn: ({ signal }) => call(api.GET(path, { signal })),
  });
  const current = photo.data;
  if (photo.error && !open)
    return (
      <Trouble
        title="Could not read the photo"
        onRetry={() => void photo.refetch()}
        trying={photo.isFetching}
      />
    );
  const picture = current?.png && (
    <img
      alt=""
      width={128}
      height={128}
      src={`data:image/png;base64,${current.png}`}
    />
  );
  return (
    <>
      {onDevice && picture}
      {current && (
        <TextButton
          atComputer
          className={current.png ? "stack s" : "ch-row"}
          onClick={() => setOpen(current)}
        >
          {picture}
          {current.png ? "Change photo" : "Add a photo"}
        </TextButton>
      )}
      {open && <PhotoSheet stored={open} onClose={() => setOpen(undefined)} />}
    </>
  );
}

/** Draw just the selected part. Only pixels from this canvas leave the browser. */
function PhotoSheet({
  stored,
  onClose,
}: {
  stored: Schema<"ProfilePhoto">;
  onClose: () => void;
}) {
  const [image, setImage] = useState<ImageBitmap>();
  const [removing, remove] = useState(false);
  const [reading, read] = useState(false);
  const [error, fail] = useState("");
  const [zoom, setZoom] = useState(100);
  const [x, setX] = useState(50);
  const [y, setY] = useState(50);
  const canvas = useRef<HTMLCanvasElement>(null);
  const { say } = useSlip();
  const version = stored.version;
  const save = useApiMutation({
    touches: ["career", "applications"],
    gcTime: 0,
    mutationFn: (png: string | null) =>
      png === null
        ? call(
            api.DELETE(path, {
              params: { query: { expected_version: version } },
            }),
          )
        : call(api.PUT(path, { body: { expected_version: version, png } })),
    onSuccess: ({ cleanup_pending }) => {
      onClose();
      if (cleanup_pending)
        say({
          text: "Chai updated Profile and will clear the old photo from disk when it can.",
        });
    },
  });
  const chooser = useChooser(
    async ([file]) => {
      fail("");
      read(true);
      try {
        if (
          !["image/jpeg", "image/png"].includes(file.type) ||
          file.size > 5_000_000
        ) {
          fail("Choose a JPEG or PNG up to 5 MB.");
          return;
        }
        if ((await pixels(file)) > 16_000_000) {
          fail("Choose a photo up to 16 megapixels.");
          return;
        }
        const bitmap = await createImageBitmap(file);
        setZoom(100);
        setX(50);
        setY(50);
        setImage(bitmap);
      } catch {
        fail("Could not read that photo. Choose another JPEG or PNG.");
      } finally {
        read(false);
      }
    },
    { label: "Choose photo", accept: "image/jpeg,image/png" },
  );
  useLayoutEffect(() => () => image?.close(), [image]);
  useLayoutEffect(() => {
    if (!image || !canvas.current) return;
    const context = canvas.current.getContext("2d")!;
    const size = (Math.min(image.width, image.height) * 100) / zoom;
    context.fillStyle = "white";
    context.fillRect(0, 0, 512, 512);
    context.drawImage(
      image,
      ((image.width - size) * x) / 100,
      ((image.height - size) * y) / 100,
      size,
      size,
      0,
      0,
      512,
      512,
    );
  }, [image, x, y, zoom]);
  const busy = save.isPending || reading;
  return (
    <Over
      title={removing ? "Remove the photo?" : "CV photo"}
      size="slim"
      onClose={onClose}
    >
      <p>
        {removing
          ? "The photo will be gone from Profile. Saved CVs and backups keep their copies."
          : `Only you can add this photo to a CV. It stays on ${thisComputer()} and in your backups.`}
      </p>
      <Fields busy={busy}>
        {image ? (
          <>
            <canvas
              aria-label="Photo as it will appear"
              ref={canvas}
              width="512"
              height="512"
              className="cv-photo"
            />
            <Field label="Zoom">
              <Input
                type="range"
                min={100}
                max={300}
                value={zoom}
                onChange={(e) => setZoom(e.target.valueAsNumber)}
              />
            </Field>
            <Field label="Left to right">
              <Input
                type="range"
                min={0}
                max={100}
                disabled={zoom === 100 && image.width <= image.height}
                value={x}
                onChange={(e) => setX(e.target.valueAsNumber)}
              />
            </Field>
            <Field label="Top to bottom">
              <Input
                type="range"
                min={0}
                max={100}
                disabled={zoom === 100 && image.height <= image.width}
                value={y}
                onChange={(e) => setY(e.target.valueAsNumber)}
              />
            </Field>
          </>
        ) : (
          stored.png && (
            <img
              className="cv-photo"
              alt="Current CV photo"
              src={`data:image/png;base64,${stored.png}`}
            />
          )
        )}
        {!removing && (
          <div className="ch-acts">
            {chooser.field}
            <Button onClick={chooser.open} main={!image}>
              {image || stored.png ? "Choose another photo" : "Choose photo"}
            </Button>
            {stored.png && !image && (
              <TextButton onClick={() => remove(true)}>Remove photo</TextButton>
            )}
          </div>
        )}
      </Fields>
      {error && <p role="alert">{error}</p>}
      {save.error && (
        <Trouble short="Check your photo">
          {isConflict(save.error)
            ? "The photo changed elsewhere. Close this sheet and open it again."
            : "Close this sheet and check the photo in Profile."}
        </Trouble>
      )}
      <div className="foot">
        <TextButton onClick={onClose}>Cancel</TextButton>
        {(image || removing) && (
          <Button
            main
            disabled={busy || isConflict(save.error)}
            onClick={() =>
              save.mutate(removing ? null : cropped(canvas.current!))
            }
          >
            {removing ? "Remove for good" : "Keep photo"}
          </Button>
        )}
      </div>
    </Over>
  );
}
